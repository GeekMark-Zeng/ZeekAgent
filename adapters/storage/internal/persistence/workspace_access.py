"""Coordinate sessions that operate on the same physical workspace."""

from sqlalchemy import select, union_all
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import Exists

from zeekagent.adapters.storage.internal.persistence.change_tables import workspace_job_owners
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies


def workspace_has_owner(
    workspace_id: str | ColumnElement[str],
    *,
    job_id: str | None = None,
    binding_id: str | ColumnElement[str] | None = None,
) -> Exists:
    active = (
        select(sessions.c.id)
        .correlate_except(sessions)
        .where(
            sessions.c.workspace_id == workspace_id,
            sessions.c.active_run_id.is_not(None),
        )
    )
    capture = (
        select(working_copies.c.id)
        .correlate_except(working_copies)
        .where(
            working_copies.c.workspace_id == workspace_id,
            working_copies.c.capture_job_id.is_not(None),
        )
    )
    owner = (
        select(workspace_job_owners.c.job_id)
        .correlate_except(workspace_job_owners)
        .where(workspace_job_owners.c.workspace_id == workspace_id)
    )
    if job_id is not None:
        capture = capture.where(working_copies.c.capture_job_id != job_id)
        owner = owner.where(workspace_job_owners.c.job_id != job_id)
    bindings = (
        select(working_copies.c.id)
        .correlate_except(working_copies)
        .where(working_copies.c.workspace_id == workspace_id)
    )
    if binding_id is not None:
        bindings = bindings.where(working_copies.c.id != binding_id)
    pending = (
        select(operations.c.id)
        .correlate_except(operations)
        .where(
            operations.c.status.in_(["running", "unknown"]),
            operations.c.snapshot_json["execution_context"]["working_copy_id"]
            .as_string()
            .in_(bindings),
        )
    )
    process = (
        select(processes.c.id)
        .correlate_except(processes)
        .where(
            processes.c.status.in_(["starting", "running", "stopping", "recovery_required"]),
            processes.c.snapshot_json["execution_context"]["working_copy_id"]
            .as_string()
            .in_(bindings),
        )
    )
    if job_id is not None:
        pending = pending.where(operations.c.job_id.is_(None) | (operations.c.job_id != job_id))
    # EXISTS stops at the first owner; an idle workspace also needs only one SQLite call.
    return union_all(active, capture, owner, pending, process).exists()


async def workspace_busy(
    connection: AsyncConnection,
    workspace_id: str,
    *,
    job_id: str | None = None,
    binding_id: str | None = None,
) -> bool:
    return bool(
        await connection.scalar(
            select(workspace_has_owner(workspace_id, job_id=job_id, binding_id=binding_id))
        )
    )
