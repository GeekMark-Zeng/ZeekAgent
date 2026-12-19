"""Read execution resources and frozen collection pages."""

from typing import Literal

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.storage.internal.persistence import execution_tables as tables
from zeekagent.adapters.storage.internal.persistence.execution_repository import get_invocation
from zeekagent.adapters.storage.internal.persistence.pagination import Paginator
from zeekagent.adapters.storage.internal.persistence.run_repository import run_row
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.events import SnapshotPage
from zeekagent.domain.execution import Attempt, Invocation

ExecutionCollection = Literal["invocations", "attempts"]


def execution_query(run_id: str, kind: ExecutionCollection) -> dict[str, JsonValue]:
    return {"resource": kind, "run_id": run_id}


async def read_execution_collection(
    transaction: Transaction, run_id: str, kind: ExecutionCollection
) -> list[dict[str, JsonValue]]:
    await run_row(transaction.connection, run_id)
    table = tables.invocations if kind == "invocations" else tables.attempts
    values = (
        await transaction.connection.execute(
            select(table.c.snapshot_json).where(table.c.run_id == run_id).order_by(table.c.ordinal)
        )
    ).scalars()
    model = Invocation if kind == "invocations" else Attempt
    return [model.model_validate(value).model_dump(mode="json") for value in values]


class ExecutionReads:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.paginator = Paginator(database)

    async def invocation(self, invocation_id: str) -> Invocation:
        async with self.database.engine.connect() as connection:
            return await get_invocation(connection, invocation_id)

    async def page(
        self,
        run_id: str,
        kind: ExecutionCollection,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> SnapshotPage:
        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            return await read_execution_collection(transaction, run_id, kind)

        return await self.paginator.page(
            execution_query(run_id, kind),
            reader,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
