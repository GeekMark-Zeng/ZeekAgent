"""Read the current session's execution directory and confirmed snapshot boundary."""

from pathlib import Path

from sqlalchemy import select

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.fork_tables import copy_snapshot_cursors
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.working_copies import WorkingCopy

s, w, c = sessions.c, workspaces.c, working_copies.c
_binding = (
    select(
        s.workspace_id,
        s.working_copy_id,
        c.session_id,
        c.workspace_id.label("copy_workspace"),
        c.snapshot_json,
        c.status,
        c.capture_job_id,
        w.canonical_root,
    )
    .select_from(
        sessions.outerjoin(working_copies, c.id == s.working_copy_id).outerjoin(
            workspaces, w.id == s.workspace_id
        )
    )
    .where(s.deleted_at.is_(None), w.deleted_at.is_(None))
)


async def execution_copy(
    database: Database, session_id: str, workspace_id: str | None
) -> WorkingCopy | None:
    """A missing or changed binding must never become an unbound host session."""
    async with database.engine.connect() as connection:
        row = (await connection.execute(_binding.where(s.id == session_id))).one_or_none()
    unavailable = ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT, "The execution directory is not available.", 409
    )
    if row is None or row.workspace_id != workspace_id:
        raise unavailable
    if row.working_copy_id is None and workspace_id is None:
        return None
    if (
        row.session_id != session_id
        or row.copy_workspace != workspace_id
        or row.status != "ready"
        or row.capture_job_id is not None
        or not row.canonical_root
    ):
        raise unavailable
    copy = WorkingCopy.model_validate(row.snapshot_json)
    if (
        copy.status != "ready"
        or copy.id != row.working_copy_id
        or copy.session_id != session_id
        or copy.workspace_id != workspace_id
        or Path(copy.root_path) != Path(row.canonical_root)
    ):
        raise unavailable
    return copy


async def has_current_snapshot(database: Database, copy_id: str) -> bool:
    cursor = copy_snapshot_cursors.c
    async with database.engine.connect() as connection:
        snapshot = await connection.scalar(
            select(cursor.snapshot_id).where(
                cursor.working_copy_id == copy_id,
                cursor.snapshot_epoch == cursor.effect_epoch,
            )
        )
    return snapshot is not None
