"""Read the session and execution boundaries for a retry or historical replay."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence import conversation_tables as history
from zeekagent.adapters.storage.internal.persistence import run_tables as tables
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import TERMINAL_STATUSES, Run


async def replay_guard(connection: AsyncConnection, run: Run) -> dict[str, Any]:
    session = (
        (
            await connection.execute(
                select(history.sessions).where(history.sessions.c.id == run.session_id)
            )
        )
        .mappings()
        .one()
    )
    if session["archived_at"] is not None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The session is archived.", 409)
    if run.status not in TERMINAL_STATUSES or session["active_run_id"] is not None:
        raise ServiceError(
            ErrorCode.SESSION_BUSY, "Finish or cancel active work before historical replay.", 409
        )
    queued = await connection.scalar(
        select(tables.runs.c.id)
        .where(tables.runs.c.session_id == run.session_id, tables.runs.c.status == "queued")
        .limit(1)
    )
    if queued is not None:
        raise ServiceError(ErrorCode.SESSION_BUSY, "The session has queued work.", 409)
    unresolved = await connection.scalar(
        select(operations.c.id)
        .join(tables.runs, tables.runs.c.id == operations.c.run_id)
        .where(
            tables.runs.c.session_id == run.session_id,
            operations.c.status.in_(["running", "unknown"]),
        )
        .limit(1)
    )
    if unresolved is not None:
        raise ServiceError(
            ErrorCode.OPERATION_RESULT_UNKNOWN,
            "Reconcile pending session effects before replay.",
            409,
            details={"operation_id": unresolved},
        )
    return dict(session)
