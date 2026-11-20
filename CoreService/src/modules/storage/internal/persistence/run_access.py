"""Read execution authority from the Run and its immutable admission record in one snapshot."""

from pydantic import ValidationError
from sqlalchemy import and_, bindparam, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.tool_permissions import RunExecutionLimit, narrower_permission
from zeekagent.modules.contracts.api.permissions import PermissionLevel
from zeekagent.modules.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.modules.storage.internal.persistence.run_tables import config_snapshots, runs

RUN_ACCESS = (
    select(
        sessions.c.permission_level,
        config_snapshots.c.snapshot_json["execution_limit"].label("issued"),
        runs.c.snapshot_json["execution_limit"].label("current"),
    )
    .select_from(
        runs.join(sessions, sessions.c.id == runs.c.session_id)
        .join(config_snapshots, config_snapshots.c.id == runs.c.config_snapshot_id)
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
    if row.issued is None and row.current is None:
        return row.permission_level, None
    try:
        issued = RunExecutionLimit.model_validate(row.issued)
        current = RunExecutionLimit.model_validate(row.current)
    except ValidationError as error:
        raise unverified() from error
    if (
        (current.id, current.work_item_id, current.mandate_id)
        != (issued.id, issued.work_item_id, issued.mandate_id)
        or current.mandate_revision < issued.mandate_revision
        or narrower_permission(issued.permission_level, current.permission_level)
        != current.permission_level
    ):
        raise unverified()
    return row.permission_level, current
