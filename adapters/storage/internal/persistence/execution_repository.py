"""Shared transactional readers and events for the execution journal."""

from typing import Any

from pydantic import JsonValue
from sqlalchemy import Select, Table, func, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence import execution_tables as tables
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
