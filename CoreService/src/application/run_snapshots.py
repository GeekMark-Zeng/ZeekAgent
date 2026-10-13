"""Capture committed run projections and continuation pages in one read view."""

from pydantic import JsonValue

from zeekagent.application.approvals import expire_approvals
from zeekagent.application.execution_reads import execution_query, read_execution_collection
from zeekagent.application.run_collections import collection_query, read_run_collection
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import RunInput, RunQuestion, RunSnapshot
from zeekagent.persistence.approval_repository import approval_query, read_approvals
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
            await expire_approvals(transaction)
            run = run_record(await run_row(transaction.connection, run_id))

            async def approvals(reader: Transaction) -> list[dict[str, JsonValue]]:
                return await read_approvals(reader, run_id=run_id)

            approval_page = await self.paginator.page_in_transaction(
                transaction,
                approval_query(run_id=run_id),
                approvals,
                limit=self.page_size,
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

            async def questions(reader: Transaction) -> list[dict[str, JsonValue]]:
                return await read_run_collection(reader, run_id, "questions")

            async def inputs(reader: Transaction) -> list[dict[str, JsonValue]]:
                return await read_run_collection(reader, run_id, "inputs")

            question_page = await self.paginator.page_in_transaction(
                transaction,
                collection_query(run_id, "questions"),
                questions,
                limit=self.page_size,
            )
            input_page = await self.paginator.page_in_transaction(
                transaction,
                collection_query(run_id, "inputs"),
                inputs,
                limit=self.page_size,
            )

            async def invocations(reader: Transaction) -> list[dict[str, JsonValue]]:
                return await read_execution_collection(reader, run_id, "invocations")

            invocation_page = await self.paginator.page_in_transaction(
                transaction,
                execution_query(run_id, "invocations"),
                invocations,
                limit=self.page_size,
            )
            links = {}
            if approval_page.next_cursor is not None:
                links["approvals"] = (
                    f"/api/v1/approvals?run_id={run_id}&cursor={approval_page.next_cursor}"
                )
            for collection, captured in (
                ("questions", question_page),
                ("inputs", input_page),
                ("invocations", invocation_page),
            ):
                if captured.next_cursor is not None:
                    links[collection] = (
                        f"/api/v1/runs/{run_id}/{collection}?cursor={captured.next_cursor}"
                    )
            if page.next_cursor is not None:
                links["messages"] = (
                    f"/api/v1/sessions/{run.session_id}/messages?cursor={page.next_cursor}"
                )
            window = await event_window(transaction.connection)
            return RunSnapshot(
                snapshot_version=max(1, window.head),
                snapshot_cursor=window.cursor(EventScope(run_id=run.id), window.head),
                run=run,
                messages=[Message.model_validate(item) for item in page.items],
                questions=[RunQuestion.model_validate(item) for item in question_page.items],
                inputs=[RunInput.model_validate(item) for item in input_page.items],
                approvals=approval_page.items,
                invocations=invocation_page.items,
                checkpoint_sync=run.checkpoint_sync,
                page_links=links,
            )
