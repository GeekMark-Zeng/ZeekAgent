"""Read execution authority from the Run and its immutable admission record in one snapshot."""

from pydantic import ValidationError
from sqlalchemy import and_, bindparam, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.tool_permissions import RunExecutionLimit, narrower_permission
from zeekagent.modules.contracts.api.permissions import PermissionLevel
from zeekagent.modules.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_routes import (
    routes_for_files,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.receiver_passages import (
    require_legacy_receiver_scope,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.receiver_settings import (
    receiver_ceiling,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_task_scope import (
    task_requires_review,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    source_model_routes,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    mandates,
    objectives,
    run_grants,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.run_tables import config_snapshots, runs

RUN_ACCESS = (
    select(
        sessions.c.permission_level,
        config_snapshots.c.snapshot_json["execution_limit"].label("issued"),
        run_grants.c.issued_limit.label("adopted"),
        and_(
            run_grants.c.session_id == runs.c.session_id,
            run_grants.c.development_id == runs.c.snapshot_json["development_id"].as_string(),
            run_grants.c.config_digest == config_snapshots.c.digest,
            run_grants.c.config_digest == runs.c.snapshot_json["config_digest"].as_string(),
            run_grants.c.source_generation < runs.c.generation,
        ).label("adoption_verified"),
        runs.c.snapshot_json["execution_limit"].label("current"),
        runs.c.snapshot_json["execution_limit_ref"].as_string().label("limit_ref"),
        select(assignments.c.id)
        .where(assignments.c.run_id == runs.c.id)
        .correlate(runs)
        .exists()
        .label("assigned"),
    )
    .select_from(
        runs.join(sessions, sessions.c.id == runs.c.session_id)
        .join(config_snapshots, config_snapshots.c.id == runs.c.config_snapshot_id)
        .outerjoin(run_grants, run_grants.c.run_id == runs.c.id)
        .outerjoin(workspaces, workspaces.c.id == sessions.c.workspace_id)
    )
    .where(
        runs.c.id == bindparam("run"),
        runs.c.session_id == bindparam("session"),
        sessions.c.deleted_at.is_(None),
        or_(
            sessions.c.workspace_id.is_(None),
            and_(workspaces.c.id.is_not(None), workspaces.c.deleted_at.is_(None)),
        ),
    )
)


_MANAGED_ACCESS = (
    select(
        assignments.c.status,
        assignments.c.run_limit_ref,
        assignments.c.work_item_id,
        assignments.c.generation,
        runs.c.generation.label("run_generation"),
        work_items.c.intent,
        objectives.c.intent.label("parent_intent"),
        task_requires_review().label("review_required"),
        mandates.c.status.label("grant_status"),
        receiver_ceiling(work_items.c.id).label("permission_ceiling"),
        mandates.c.allowed_model_routes,
    )
    .select_from(
        assignments.join(runs, runs.c.id == assignments.c.run_id)
        .join(work_items, work_items.c.id == assignments.c.work_item_id)
        .join(objectives, objectives.c.id == work_items.c.objective_id)
        .outerjoin(
            mandates,
            and_(mandates.c.id == bindparam("mandate"), mandates.c.objective_id == objectives.c.id),
        )
    )
    .where(
        assignments.c.run_id == bindparam("run"),
        assignments.c.status.in_(("active", "review_required")),
    )
)


def unverified() -> ServiceError:
    return ServiceError(
        ErrorCode.PERMISSION_DENIED,
        "This Run's execution permission record needs review.",
        403,
        details={"reason": "run_limit_unverified"},
    )


async def read_run_access(
    connection: AsyncConnection, session_id: str, run_id: str
) -> tuple[PermissionLevel, RunExecutionLimit | None]:
    row = (
        await connection.execute(RUN_ACCESS, {"run": run_id, "session": session_id})
    ).one_or_none()
    if row is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "The Run or its workspace is unavailable.", 404
        )
    issued_record = row.issued
    if row.adopted is not None:
        if issued_record is not None or not row.adoption_verified or row.limit_ref is None:
            raise unverified()
        issued_record = row.adopted
    if issued_record is None and row.current is None:
        if row.limit_ref is not None or row.assigned:
            raise unverified()
        return row.permission_level, None
    try:
        issued = RunExecutionLimit.model_validate(issued_record)
        current = RunExecutionLimit.model_validate(row.current)
    except ValidationError as error:
        raise unverified() from error
    if (
        (row.limit_ref is not None and row.limit_ref != current.id)
        or (current.id, current.work_item_id, current.mandate_id)
        != (issued.id, issued.work_item_id, issued.mandate_id)
        or current.mandate_revision < issued.mandate_revision
        or current.permission_epoch < issued.permission_epoch
        or current.source_passages_verified != issued.source_passages_verified
        or current.development_history_only != issued.development_history_only
        or narrower_permission(
            issued.authorized_permission or issued.permission_level,
            current.authorized_permission or current.permission_level,
        )
        != (current.authorized_permission or current.permission_level)
        or narrower_permission(
            current.authorized_permission or issued.permission_level, current.permission_level
        )
        != current.permission_level
    ):
        raise unverified()
    if issued.allowed_model_routes is not None and (
        current.allowed_model_routes is None
        or not current.allowed_model_routes.items() <= issued.allowed_model_routes.items()
    ):
        raise unverified()
    if current.allowed_model_routes is not None:
        binding = (
            await connection.execute(
                _MANAGED_ACCESS, {"run": run_id, "mandate": current.mandate_id}
            )
        ).one_or_none()
        if binding is not None and (
            binding.run_limit_ref != current.id
            or binding.work_item_id != current.work_item_id
            or binding.generation != binding.run_generation
            or binding.status != "active"
            or binding.review_required
            or binding.grant_status != "active"
            or "stopped" in (binding.intent, binding.parent_intent)
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The managed execution has stopped or requires review.",
                403,
                details={"reason": "managed_execution_suspended"},
            )
        if binding is not None:
            current.permission_level = narrower_permission(
                current.permission_level, binding.permission_ceiling
            )
            current.allowed_model_routes = {
                key: value
                for key, value in current.allowed_model_routes.items()
                if (binding.allowed_model_routes or {}).get(key) == value
            }
    return row.permission_level, current


async def read_run_model_routes(
    connection: AsyncConnection, session_id: str, run_id: str, *, handoff_id: str | None = None
) -> dict[str, str]:
    _, limit = await read_run_access(connection, session_id, run_id)
    allowed = None
    if limit is not None and limit.allowed_model_routes is not None:
        live = await source_model_routes(connection, limit.mandate_id, work_item=limit.work_item_id)
        allowed = {
            key: value
            for key, value in limit.allowed_model_routes.items()
            if live.get(key) == value
        }
        if allowed and not limit.source_passages_verified:
            await require_legacy_receiver_scope(connection, limit.work_item_id, limit.mandate_id)
    scoped = await routes_for_files(connection, session_id, run_id, allowed, handoff_id)
    if scoped is None:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The source model grant is unavailable.", 403
        )
    return scoped
