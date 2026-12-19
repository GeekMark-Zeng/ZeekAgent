"""Pin the conversation chosen for an independent development and wait for native admission."""

from sqlalchemy import case, or_, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.development_repository import TERMINAL
from zeekagent.adapters.storage.internal.persistence.development_tables import developments
from zeekagent.adapters.storage.internal.persistence.hyperagent import native_bindings
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.target_directory import lookup
from zeekagent.adapters.storage.internal.persistence.resource_scope import require_session
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_native_reference import NativeReference, SessionDestination
from zeekagent.domain.runs import TERMINAL_STATUSES
from zeekagent.domain.serialization import content_digest


def changed() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The selected session is unavailable or its scope changed.",
        409,
        details={"reason": "session_destination_changed"},
    )


def binding(row: RowMapping) -> str:
    # Finishing the previous turn changes the session version but not its identity or defaults.
    return content_digest(
        [
            row[key]
            for key in (
                "id",
                "workspace_id",
                "working_copy_id",
                "context_epoch",
                "execution_mode",
                "model_ref",
                "reasoning_effort",
            )
        ]
    )


async def capture(conn: AsyncConnection, session: str) -> NativeReference:
    row = await require_session(conn, session, writable=True)
    workspaces = await lookup(conn, row["workspace_id"]) if row["workspace_id"] else []
    if len(workspaces) != 1 or row["deletion_job_id"]:
        raise changed()
    return NativeReference(
        reference=session,
        session_id=session,
        workspace=workspaces[0],
        new_session_task=SessionDestination(
            binding_digest=binding(row), permission_ceiling=row["permission_level"]
        ),
    )


def is_busy(identifier: ColumnElement[str] | str) -> ColumnElement[bool]:
    occupied = or_(
        sessions.c.active_run_id.is_not(None),
        select(developments.c.id)
        .where(
            developments.c.session_id == sessions.c.id,
            developments.c.status.not_in(TERMINAL),
        )
        .correlate_except(developments)
        .exists(),
        select(runs.c.id)
        .where(
            runs.c.session_id == sessions.c.id,
            (runs.c.status.not_in(TERMINAL_STATUSES)) | unsettled_work,
        )
        .correlate_except(runs)
        .exists(),
    )
    return (
        select(sessions.c.id)
        .where(
            sessions.c.id == identifier,
            sessions.c.archived_at.is_(None),
            sessions.c.deleted_at.is_(None),
            sessions.c.deletion_job_id.is_(None),
            occupied,
        )
        .correlate_except(sessions)
        .exists()
    )


def waiting_item() -> ColumnElement[bool]:
    target = target_resolutions.alias("session_destination")
    t, w = target.c, work_items.c
    return (
        select(t.id)
        .where(
            t.work_item_id == w.id,
            t.objective_id == w.objective_id,
            t.input_revision == w.input_revision,
            t.basis == "existing_session",
            is_busy(t.workspace_reference),
        )
        .correlate(work_items)
        .exists()
    )


def effective_ceiling(issued: ColumnElement[str]) -> ColumnElement[str]:
    receipt = native_bindings.target_binding()
    proof = receipt.selected_columns.coordinator_binding_snapshot
    cap = (
        receipt.with_only_columns(proof["new_session_task"]["permission_ceiling"].as_string())
        .where(transitions.c.id == "native_target:" + target_resolutions.c.id)
        .correlate(target_resolutions)
        .scalar_subquery()
    )
    return case(
        (
            (target_resolutions.c.basis == "existing_session") & (issued != "workspace_readonly"),
            case(
                {"full": issued, "workspace_full": "workspace_full"},
                value=cap,
                else_="workspace_readonly",
            ),
        ),
        else_=issued,
    )


async def for_dispatch(conn: AsyncConnection, target: str) -> NativeReference:
    pin = await native_bindings.for_target(conn, target)
    if not pin or not pin.new_session_task or pin.reference != pin.session_id:
        raise changed()
    try:
        live = await capture(conn, pin.session_id)
    except ServiceError as error:
        raise changed() from error
    if (
        live.workspace.id != pin.workspace.id
        or live.workspace.location_epoch != pin.workspace.location_epoch
        or not live.new_session_task
        or live.new_session_task.binding_digest != pin.new_session_task.binding_digest
    ):
        raise changed()
    if await conn.scalar(select(is_busy(pin.session_id))):
        raise ServiceError(
            ErrorCode.SESSION_BUSY, "Waiting for the selected session.", 409, retryable=True
        )
    return pin
