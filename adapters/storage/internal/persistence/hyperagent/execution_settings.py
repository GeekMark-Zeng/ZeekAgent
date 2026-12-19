"""Resolve and record work-item settings against the original source and active assignment."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    sessions,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.development_tables import developments
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_matching import (
    work_item_files,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_routes import dispatch_files
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.native_bindings import (
    ADOPTION_ACTION,
    ADOPTION_PREFIX,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    execution_source,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.receiver_images import (
    required_image_types,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.receiver_settings import (
    receiver_ceiling,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    task_plan_revision,
    task_requires_review,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.session_destinations import (
    effective_ceiling,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import require_activation
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_grants import (
    active_source_mandate,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    mandates,
    objectives,
    setting_changes,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_access import (
    read_run_access,
    read_run_model_routes,
)
from zeekagent.adapters.storage.internal.persistence.run_repository import (
    run_event,
    run_record,
    run_row,
    save_run,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import config_snapshots, runs
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_execution_settings import (
    HyperTaskSettingsPatch,
    HyperTaskSettingsReceipt,
    ResolvedWorkItemModel,
)
from zeekagent.domain.hyper_objectives import HyperExecutionPreferences
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.runs import TERMINAL_STATUSES, Run
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.tool_permissions import narrower_permission
from zeekagent.ports.api.permissions import PermissionLevel

RESTART = "restart_with_settings"


@dataclass(frozen=True)
class WorkItemSettings:
    item: str
    objective: str
    workspace: str
    session: str | None
    development: str | None
    run: str | None
    generation: int | None
    revision: int
    control_epoch: int
    parent_epoch: int
    input_revision: int
    source: str
    mandate: str
    mandate_version: int
    ceiling: PermissionLevel
    preferences: HyperExecutionPreferences
    routes: dict[str, str]
    active: bool
    needs_tools: bool
    image_types: tuple[str, ...]
    outcome: str | None


def conflict(reason: str, message: str) -> ServiceError:
    return ServiceError(ErrorCode.DEPENDENCY_CONFLICT, message, 409, details={"reason": reason})


async def read_settings(conn: AsyncConnection, item_id: str, *, routes: bool) -> WorkItemSettings:
    w, g, a, x = work_items.c, objectives.c, assignments.c, target_resolutions.c
    row = (
        (
            await conn.execute(
                select(
                    w.id,
                    w.objective_id,
                    w.workspace_id,
                    w.session_id,
                    w.development_id,
                    w.settings_revision,
                    w.execution_settings,
                    x.basis,
                    x.outcome,
                    w.control_epoch,
                    g.control_epoch.label("parent_epoch"),
                    w.input_revision,
                    w.management_state,
                    w.intent,
                    g.intent.label("parent_intent"),
                    task_requires_review().label("review_required"),
                    task_plan_revision().label("plan_revision"),
                    workspaces.c.deleted_at,
                    workspaces.c.archived_at,
                    a.run_id,
                    a.generation,
                    inputs.c.id.label("source"),
                    mandates.c.id.label("mandate"),
                    mandates.c.version.label("mandate_version"),
                    effective_ceiling(receiver_ceiling(w.id)).label("permission_ceiling"),
                )
                .select_from(
                    work_items.join(objectives, g.id == w.objective_id)
                    .join(workspaces, workspaces.c.id == w.workspace_id)
                    .outerjoin(
                        target_resolutions,
                        and_(
                            x.work_item_id == w.id,
                            x.input_revision == w.input_revision,
                            x.objective_id == w.objective_id,
                        ),
                    )
                    .outerjoin(
                        inputs,
                        and_(
                            inputs.c.id == execution_source(target_resolutions),
                            inputs.c.objective_id == g.id,
                            inputs.c.issuer_kind == "user",
                        ),
                    )
                    .outerjoin(mandates, active_source_mandate)
                    .outerjoin(assignments, and_(a.work_item_id == w.id, a.status == "active"))
                )
                .where(w.id == item_id)
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Work item not found.", 404)
    if (
        row.management_state != "managed"
        or "stopped" in (row.intent, row.parent_intent)
        or row.review_required
        or row.input_revision != row.plan_revision
        or row.deleted_at
        or row.archived_at
    ):
        raise conflict(
            "work_item_control_changed", "Review the current objective, work item and workspace."
        )
    if not row.mandate or not row.source:
        raise conflict(
            "source_dispatch_not_authorized", "The original workspace mandate is unavailable."
        )
    allowed: dict[str, str] = {}
    needs_tools = False
    image_run = row.run_id
    if routes and row.session_id:
        needs_tools = bool(await work_item_files(conn, row.id, row.workspace_id, row.source))
    if row.session_id:
        bound = (
            await conn.execute(
                select(
                    runs.c.session_id,
                    runs.c.generation,
                    runs.c.status,
                    runs.c.snapshot_json["development_id"].as_string().label("development"),
                )
                .join(sessions, sessions.c.id == runs.c.session_id)
                .where(
                    runs.c.id == row.run_id,
                    sessions.c.workspace_id == row.workspace_id,
                    sessions.c.deleted_at.is_(None),
                    sessions.c.archived_at.is_(None),
                )
            )
        ).first()
        if not bound or (bound.session_id, bound.generation, bound.development) != (
            row.session_id,
            row.generation,
            row.development_id,
        ):
            raise conflict(
                "execution_scope_changed", "The original workspace execution needs review."
            )
        if routes:
            allowed = await read_run_model_routes(conn, row.session_id, row.run_id)
            needs_tools = needs_tools or bound.status in {"waiting_input", "waiting_approval"}
    elif routes:
        files = await dispatch_files(conn, row.id, row.workspace_id, row.source, row.mandate)
        allowed, needs_tools = files.routes, files.requires_tools
        if row.basis in ("native_task", "native_run"):
            t = transitions.c
            image_run = await conn.scalar(
                select(t.scope_id).where(
                    t.id == ADOPTION_PREFIX + row.id,
                    t.action == ADOPTION_ACTION,
                    t.objective_id == row.objective_id,
                    t.status == "pending",
                )
            )
    images = await required_image_types(conn, image_run) if routes and image_run else ()
    return WorkItemSettings(
        row.id,
        row.objective_id,
        row.workspace_id,
        row.session_id,
        row.development_id,
        row.run_id,
        row.generation,
        row.settings_revision,
        row.control_epoch,
        row.parent_epoch,
        row.input_revision,
        row.source,
        row.mandate,
        row.mandate_version,
        row.permission_ceiling,
        HyperExecutionPreferences.model_validate(row.execution_settings),
        allowed,
        row.intent == "active" and row.parent_intent == "active",
        needs_tools,
        images,
        row.outcome,
    )


async def turn_settings(
    conn: AsyncConnection, session: str, development: str | None, *, unfinished: bool = False
) -> WorkItemSettings | None:
    w = work_items.c
    query = select(w.id).where(w.session_id == session, w.management_state == "managed")
    if development:
        query = query.where(w.development_id == development)
    elif unfinished:
        query = query.join(developments, developments.c.id == w.development_id).where(
            developments.c.status.not_in(("completed", "cancelled"))
        )
    else:
        return None
    item = await conn.scalar(query.limit(1))
    if not item:
        return None
    target = await read_settings(conn, item, routes=True)
    if (
        target.run
        and not target.routes
        and await conn.scalar(
            select(runs.c.id).where(runs.c.id == target.run, stale_execution_input())
        )
    ):
        raise conflict(
            "managed_assignment_changed",
            "The previous execution read a superseded delivery. Revalidate the current version.",
        )
    return target


def preferences_for(
    target: WorkItemSettings, patch: HyperTaskSettingsPatch, expected: int
) -> HyperExecutionPreferences:
    if "expected_run_id" in patch.model_fields_set and patch.expected_run_id != target.run:
        raise conflict(
            "execution_scope_changed",
            "The workspace execution changed. Review its current settings.",
        )
    if target.revision != expected:
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT,
            "The work-item settings changed.",
            412,
            details={"current_version": target.revision, "expected_version": expected},
        )
    if (target.control_epoch, target.parent_epoch) != (
        patch.control_epoch,
        patch.objective_control_epoch,
    ):
        raise conflict("work_item_control_changed", "The work-item control decision changed.")
    updates = patch.model_dump(
        include={"model_ref", "reasoning_effort", "permission_level"}, exclude_unset=True
    )
    if patch.permission_level is not None:
        if narrower_permission(target.ceiling, patch.permission_level) != patch.permission_level:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The original mandate does not grant this permission level.",
                403,
                details={
                    "reason": "mandate_permission_required",
                    "permission_ceiling": target.ceiling,
                },
            )
    elif target.preferences.permission_level is not None:
        # A shared objective can request more than this destination session granted.
        updates["permission_level"] = narrower_permission(
            target.ceiling, target.preferences.permission_level
        )
    if (
        "model_ref" in updates
        and updates["model_ref"] != target.preferences.model_ref
        and "reasoning_effort" not in updates
    ):
        updates["reasoning_effort"] = None
    return target.preferences.model_copy(update=updates)


async def save_settings(
    tx: Transaction,
    target: WorkItemSettings,
    desired: HyperExecutionPreferences,
    patch: HyperTaskSettingsPatch,
    resolved: ResolvedWorkItemModel | None,
    *,
    source_input: str | None = None,
    source_ranges: tuple[tuple[int, int], ...] = (),
) -> MutationResult:
    now = utc_now().isoformat()
    permission_changed = (
        patch.permission_level is not None
        and desired.permission_level != target.preferences.permission_level
    )
    change_model = resolved is not None and (desired.model_ref, desired.reasoning_effort) != (
        target.preferences.model_ref,
        target.preferences.reasoning_effort,
    )
    t = transitions.c
    confirmed = False
    if resolved and target.run is None and not change_model and not permission_changed:
        confirmed = bool(
            await tx.connection.scalar(
                select(t.id).where(
                    t.id == f"dispatch:{target.item}:{target.input_revision}",
                    t.scope_id == target.item,
                    t.action == "dispatch",
                    t.status == "blocked",
                    t.reason == "receiver_settings_unclear",
                )
            )
        )
    previous_restart = await tx.connection.scalar(
        select(t.id)
        .where(
            t.scope_kind == "work_item",
            t.scope_id == target.item,
            t.action == RESTART,
            t.status == "pending",
            t.expected_version == target.revision,
        )
        .limit(1)
    )
    restart = bool(previous_restart and not change_model)
    if patch.apply_mode == "stop_then_restart" and target.run and resolved:
        active = (
            await tx.connection.execute(
                select(
                    runs.c.status,
                    config_snapshots.c.snapshot_json["model_binding"][
                        "provider_resource_id"
                    ].as_string(),
                    config_snapshots.c.snapshot_json["model_binding"]["profile"][
                        "name"
                    ].as_string(),
                    config_snapshots.c.snapshot_json["model_binding"]["profile"][
                        "reasoning_effort"
                    ].as_string(),
                )
                .join(runs, runs.c.config_snapshot_id == config_snapshots.c.id)
                .where(runs.c.id == target.run)
            )
        ).one()
        if active.status not in TERMINAL_STATUSES:
            restart = tuple(active[1:]) != resolved
        if restart:
            await require_activation(tx.connection)
        if restart and not target.active:
            raise conflict(
                "work_item_control_changed",
                "Resume coordination before requesting an immediate model change.",
            )
    receipt = HyperTaskSettingsReceipt(
        task_id=target.item,
        task_title=target.outcome,
        objective_id=target.objective,
        settings_revision=target.revision,
        requested_settings=desired,
        model_effect="pending_restart" if restart else "next_turn" if change_model else "unchanged",
        permission_effect=("next_tool" if target.run else "next_run")
        if permission_changed
        else "unchanged",
        run_id=target.run,
    )
    if change_model or permission_changed or confirmed or (restart and not previous_restart):
        t = transitions.c
        revision = target.revision + 1
        decision = new_id("hsettings")
        if permission_changed and target.run and target.session and desired.permission_level:
            _, limit = await read_run_access(tx.connection, target.session, target.run)
            if (
                not limit
                or limit.work_item_id != target.item
                or limit.mandate_id != target.mandate
                or narrower_permission(
                    limit.authorized_permission or limit.permission_level, desired.permission_level
                )
                != desired.permission_level
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The Run's original authority needs review.",
                    403,
                    details={"reason": "run_limit_unverified"},
                )
            limit.authorized_permission = limit.authorized_permission or limit.permission_level
            if (
                limit.permission_level != desired.permission_level
                and narrower_permission(limit.permission_level, desired.permission_level)
                == desired.permission_level
            ):
                limit.permission_epoch += 1
            limit.permission_level = desired.permission_level
            run = run_record(await run_row(tx.connection, target.run))
            saved = await save_run(
                tx,
                run.model_copy(update={"execution_limit": limit, "execution_limit_ref": limit.id}),
            )
            await run_event(
                tx, saved, "run.status", {"status": saved.status, "version": saved.version}
            )
        await tx.connection.execute(
            update(work_items)
            .where(work_items.c.id == target.item)
            .values(
                execution_settings=desired.model_dump(mode="json"),
                settings_revision=revision,
                updated_at=now,
                version=work_items.c.version + 1,
            )
        )
        record: dict[str, Any] = {
            "actor": "local_user",
            "source": target.source,
            "mandate": target.mandate,
            "mandate_revision": target.mandate_version,
            "database_epoch": patch.database_epoch,
            "control_epoch": target.control_epoch,
            "objective_control_epoch": target.parent_epoch,
            "input_revision": target.input_revision,
            "run_id": target.run,
            "generation": target.generation,
            "before": target.preferences.model_dump(mode="json"),
            "after": desired.model_dump(mode="json"),
            "model_effect": receipt.model_effect,
            "permission_effect": receipt.permission_effect,
        }
        if confirmed:
            record["reason"] = "receiver_settings_confirmed"
        if source_input:
            record["control_input"] = source_input
            record["control_ranges"] = source_ranges
        await tx.connection.execute(
            insert(setting_changes).values(
                id=decision,
                work_item_id=target.item,
                settings_revision=revision,
                decision=record,
                created_at=now,
            )
        )
        # A leased first turn must prepare the new model before it can publish a Run.
        await tx.connection.execute(
            update(transitions)
            .where(
                t.scope_id == target.item,
                t.scope_kind == "work_item",
                t.action == "dispatch",
                t.status.in_(("leased", "blocked")),
            )
            .values(
                status="released",
                lease_token=None,
                reason="execution_settings_changed",
                updated_at=now,
                version=t.version + 1,
            )
        )
        if not target.run:
            await tx.connection.execute(
                update(work_items)
                .where(
                    work_items.c.id == target.item,
                    work_items.c.dispatch_state == "dispatch_blocked",
                )
                .values(dispatch_state="ready", ready_since=now)
            )
        await tx.connection.execute(
            update(transitions)
            .where(
                t.scope_id == target.item,
                t.scope_kind == "work_item",
                t.action == RESTART,
                t.status.in_(("pending", "held")),
            )
            .values(status="superseded", updated_at=now, version=t.version + 1)
        )
        if restart:
            await tx.connection.execute(
                insert(transitions).values(
                    id=new_id("hcontrol"),
                    objective_id=target.objective,
                    scope_kind="work_item",
                    scope_id=target.item,
                    cause_ref=decision,
                    action=RESTART,
                    status="pending",
                    input_revision=target.input_revision,
                    database_epoch=patch.database_epoch,
                    expected_version=revision,
                    created_at=now,
                    updated_at=now,
                )
            )
        if not source_input:
            # Conversation intake versions and publishes the shared objective in this transaction.
            g = objectives.c
            version = await tx.connection.scalar(
                update(objectives)
                .where(g.id == target.objective)
                .values(version=g.version + 1, updated_at=now)
                .returning(g.version)
            )
            await tx.append_event(
                EventDraft(
                    type="hyper.objective.changed",
                    payload={"objective_id": target.objective, "version": version},
                )
            )
        tx.may_unblock_runs = True
        receipt.settings_revision = revision
    return MutationResult(
        status_code=200,
        body=receipt.model_dump(mode="json"),
        headers={"ETag": f'"{receipt.settings_revision}"'},
    )


ResolveModel = Callable[
    [WorkItemSettings, HyperExecutionPreferences], Awaitable[ResolvedWorkItemModel]
]
CancelRun = Callable[[Transaction, RowMapping, str], Awaitable[Run]]


@dataclass(frozen=True)
class PreparedEdit:
    target: WorkItemSettings
    patch: HyperTaskSettingsPatch
    desired: HyperExecutionPreferences
    model: ResolvedWorkItemModel | None


async def prepare_edit(
    target: WorkItemSettings, patch: HyperTaskSettingsPatch, version: int, resolve: ResolveModel
) -> PreparedEdit:
    proposed = preferences_for(target, patch, version)
    resolved = None
    if patch.model_fields_set & {"model_ref", "reasoning_effort"}:
        resolved = await resolve(target, proposed)
        previous = target.preferences
        if (
            previous.reasoning_effort
            and previous.model_ref
            and proposed.model_ref
            and previous.model_ref != proposed.model_ref
            and previous.model_ref.partition("/")[2] == resolved.model
            and "reasoning_effort" not in patch.model_fields_set
        ):
            # Only an alternate reference to the same enabled provider can retain its effort.
            try:
                original = await resolve(target, previous)
            except ServiceError:
                pass  # Switching away from an unavailable provider is still valid.
            else:
                if (original.provider, original.model) == (resolved.provider, resolved.model):
                    proposed = proposed.model_copy(
                        update={"reasoning_effort": previous.reasoning_effort}
                    )
                    resolved = original
    return PreparedEdit(target, patch, proposed, resolved)


async def apply_edit(
    tx: Transaction,
    current: WorkItemSettings,
    edit: PreparedEdit,
    cancel: CancelRun,
    *,
    source_input: str | None = None,
    source_ranges: tuple[tuple[int, int], ...] = (),
) -> MutationResult:
    if current != edit.target:
        raise conflict(
            "work_item_control_changed", "The work-item authority changed during configuration."
        )
    result = await save_settings(
        tx,
        current,
        edit.desired,
        edit.patch,
        edit.model,
        source_input=source_input,
        source_ranges=source_ranges,
    )
    if result.body.get("model_effect") == "pending_restart" and current.run:
        await cancel(
            tx,
            await run_row(tx.connection, current.run),
            "Settling this execution before applying the requested work-item model.",
        )
    return result


async def patch_execution_settings(
    database: Database,
    item: str,
    patch: HyperTaskSettingsPatch,
    key: str,
    version: int,
    resolve: ResolveModel,
    cancel: CancelRun,
) -> MutationResult:
    model_edit = bool(patch.model_fields_set & {"model_ref", "reasoning_effort"})
    prepared: PreparedEdit | None = None

    async def prepare() -> None:
        nonlocal prepared
        async with database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            target = await read_settings(conn, item, routes=True)
        prepared = await prepare_edit(target, patch, version, resolve)

    async def apply(tx: Transaction) -> MutationResult:
        current = await read_settings(tx.connection, item, routes=model_edit)
        # Keep the public If-Match and execution-scope errors when the writer wins a race.
        desired = preferences_for(current, patch, version)
        edit = prepared or PreparedEdit(current, patch, desired, None)
        return await apply_edit(tx, current, edit, cancel)

    return await database.mutate(
        "PATCH",
        f"/api/v1/hyperagent/tasks/{item}/execution-settings",
        key,
        patch.model_dump(mode="json", exclude_unset=True),
        apply,
        prepare=prepare if model_edit else None,
        semantic_headers={"If-Match": f'"{version}"'},
        expected_database_epoch=patch.database_epoch,
    )
