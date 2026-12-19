"""Read durable questions and input records independently of event retention."""

from typing import Literal

from pydantic import JsonValue

from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.run_repository import read_run_collection, run_row
from zeekagent.adapters.storage.api.transactions import Database, Transaction
from zeekagent.domain.events import SnapshotPage

RunCollection = Literal["questions", "inputs"]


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
