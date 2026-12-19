"""Shared transactional readers and events for the execution journal."""

from typing import Any

from pydantic import JsonValue
from sqlalchemy import Select, Table, bindparam, func, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence import execution_tables as tables
from zeekagent.adapters.storage.internal.persistence.run_repository import (
    run_row,
    visible_run_snapshots,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft, EventName
from zeekagent.domain.execution import Attempt, Invocation
from zeekagent.domain.runs import Run


def nested_invocation_ids() -> Select[Any]:
    return select(tables.invocations.c.id).where(
        or_(
            tables.invocations.c.parent_id.is_not(None),
            tables.invocations.c.snapshot_json["kind"].as_string() == "subagent",
        )
    )


async def snapshot(connection: AsyncConnection, table: Table, resource_id: str) -> Any:
    value = await connection.scalar(select(table.c.snapshot_json).where(table.c.id == resource_id))
    if value is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Execution resource not found.", 404)
    return value


async def get_invocation(connection: AsyncConnection, resource_id: str) -> Invocation:
    return Invocation.model_validate(await snapshot(connection, tables.invocations, resource_id))


async def get_attempt(connection: AsyncConnection, resource_id: str) -> Attempt:
    return Attempt.model_validate(await snapshot(connection, tables.attempts, resource_id))


_attempt_context = (
    select(
        tables.attempts.c.snapshot_json,
        tables.invocations.c.snapshot_json,
        visible_run_snapshots.c.snapshot_json,
    )
    .join_from(tables.attempts, tables.invocations)
    .join(visible_run_snapshots, visible_run_snapshots.c.id == tables.attempts.c.run_id)
    .where(
        tables.attempts.c.id == bindparam("attempt_id"),
        tables.invocations.c.run_id == tables.attempts.c.run_id,
    )
)


async def attempt_context(
    connection: AsyncConnection, attempt_id: str
) -> tuple[Attempt, Invocation, Run]:
    """Load a stream's current owner and visible run in a single transaction-local read."""
    row = (await connection.execute(_attempt_context, {"attempt_id": attempt_id})).one_or_none()
    if row is None:
        # Keep the original missing resource errors for hidden runs and deleted sessions.
        missing = await get_attempt(connection, attempt_id)
        await run_row(connection, missing.run_id)
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Execution resource not found.", 404)
    attempt = Attempt.model_validate(row[0])
    invocation = Invocation.model_validate(row[1])
    run = Run.model_validate(row[2])
    if (
        attempt.id != attempt_id
        or attempt.invocation_id != invocation.id
        or attempt.run_id != invocation.run_id
        or invocation.run_id != run.id
    ):
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Inconsistent stream ownership.", 409)
    return attempt, invocation, run


async def next_ordinal(transaction: Transaction, table: Table, run_id: str) -> int:
    return 1 + int(
        await transaction.connection.scalar(
            select(func.coalesce(func.max(table.c.ordinal), 0)).where(table.c.run_id == run_id)
        )
        or 0
    )


async def execution_event(
    transaction: Transaction,
    run: Run,
    invocation: Invocation,
    event_type: EventName,
    payload: dict[str, JsonValue],
    attempt_id: str | None = None,
) -> None:
    await transaction.append_event(
        EventDraft(
            type=event_type,
            payload=payload,
            run_id=run.id,
            session_id=run.session_id,
            turn_id=run.turn_id,
            generation=invocation.generation,
            invocation_id=invocation.id,
            attempt_id=attempt_id,
        )
    )
