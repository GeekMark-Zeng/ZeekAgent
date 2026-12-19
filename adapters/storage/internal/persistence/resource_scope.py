"""Validate resource visibility and admission inside the caller's transaction."""

from sqlalchemy import select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.domain.errors import ErrorCode, ServiceError


async def require_workspace(
    connection: AsyncConnection, identifier: str, *, writable: bool = False
) -> RowMapping:
    row = (
        (await connection.execute(select(workspaces).where(workspaces.c.id == identifier)))
        .mappings()
        .one_or_none()
    )
    if row is None or row["deleted_at"] is not None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace not found.", 404)
    if writable and row["archived_at"] is not None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "Restore the workspace before starting new work.", 409
        )
    return row


async def require_session(
    connection: AsyncConnection, identifier: str, *, writable: bool = False
) -> RowMapping:
    row = (
        (await connection.execute(select(sessions).where(sessions.c.id == identifier)))
        .mappings()
        .one_or_none()
    )
    if row is None or row["deleted_at"] is not None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
    if writable and row["archived_at"] is not None:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Restore the session before starting new work.", 403
        )
    if row["workspace_id"] is not None:
        await require_workspace(connection, row["workspace_id"], writable=writable)
    return row
