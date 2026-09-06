"""Capture committed run projections and continuation pages in one read view."""

from pydantic import JsonValue

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import RunSnapshot
from zeekagent.persistence.event_log import EventScope, event_window
from zeekagent.persistence.history_queries import message_view
from zeekagent.persistence.pagination import Paginator
from zeekagent.persistence.run_repository import run_record, run_row
from zeekagent.persistence.transactions import Database, Transaction


class RunSnapshotService:
    def __init__(self, database: Database, *, page_size: int = 100) -> None:
        self.database = database
        self.paginator = Paginator(database)
        self.page_size = page_size

    async def capture(self, run_id: str) -> RunSnapshot:
        async with self.database.transaction() as transaction:
            run = run_record(await run_row(transaction.connection, run_id))
            if run.pending_approval_ids:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "The approval projection is not available for this run.",
                    503,
                )

            async def messages(reader: Transaction) -> list[dict[str, JsonValue]]:
                values = (await reader.connection.execute(message_view(run.session_id))).scalars()
                return [Message.model_validate(value).model_dump(mode="json") for value in values]

            page = await self.paginator.page_in_transaction(
                transaction,
                {
                    "resource": "messages",
                    "session_id": run.session_id,
                    "role": None,
                    "invocation_id": None,
                },
                messages,
                limit=self.page_size,
            )
            window = await event_window(transaction.connection)
            return RunSnapshot(
                snapshot_version=max(1, window.head),
                snapshot_cursor=window.cursor(EventScope(run_id=run.id), window.head),
                run=run,
                messages=[Message.model_validate(item) for item in page.items],
                checkpoint_sync=run.checkpoint_sync,
                page_links={
                    "messages": (
                        f"/api/v1/sessions/{run.session_id}/messages?cursor={page.next_cursor}"
                    )
                }
                if page.next_cursor is not None
                else {},
            )
