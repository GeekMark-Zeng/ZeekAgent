"""Read durable questions and input records independently of event retention."""

from typing import Literal

from pydantic import JsonValue
from sqlalchemy import literal_column, select

from zeekagent.domain.events import SnapshotPage
from zeekagent.domain.runs import RunInput, RunQuestion
from zeekagent.modules.storage.api import run_tables as tables
from zeekagent.modules.storage.api.pagination import Paginator
from zeekagent.modules.storage.api.run_repository import run_row
from zeekagent.modules.storage.api.transactions import Database, Transaction

RunCollection = Literal["questions", "inputs"]


async def read_run_collection(
    transaction: Transaction,
    run_id: str,
    collection: RunCollection,
) -> list[dict[str, JsonValue]]:
    # SQLite serializes these inserts. At the same clock tick the random resource IDs
    # have no ordering semantics, and the admission events may have expired already.
    insertion = literal_column("rowid")
    if collection == "inputs":
        values = (
            await transaction.connection.execute(
                select(tables.run_inputs.c.snapshot_json)
                .where(
                    tables.run_inputs.c.run_id == run_id,
                )
                .order_by(tables.run_inputs.c.created_at, insertion)
            )
        ).scalars()
        return [RunInput.model_validate(value).model_dump(mode="json") for value in values]
    rows = (
        await transaction.connection.execute(
            select(tables.run_questions)
            .where(
                tables.run_questions.c.run_id == run_id,
            )
            .order_by(tables.run_questions.c.created_at, insertion)
        )
    ).mappings()
    return [RunQuestion.model_validate(dict(row)).model_dump(mode="json") for row in rows]


def collection_query(run_id: str, collection: RunCollection) -> dict[str, JsonValue]:
    return {"resource": "run_" + collection, "run_id": run_id}


class RunCollectionService:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.paginator = Paginator(database)

    async def page(
        self,
        run_id: str,
        collection: RunCollection,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> SnapshotPage:
        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            await run_row(transaction.connection, run_id)
            return await read_run_collection(transaction, run_id, collection)

        return await self.paginator.page(
            collection_query(run_id, collection),
            reader,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
