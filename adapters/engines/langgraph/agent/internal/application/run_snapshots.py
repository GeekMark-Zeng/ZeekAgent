"""Capture committed run projections and continuation pages in one read view."""

from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
    collection_query,
)
from zeekagent.adapters.engines.langgraph.execution.api.approvals import expire_approvals
from zeekagent.adapters.storage.api.approval_repository import approval_query, read_approvals
from zeekagent.adapters.storage.api.event_log import EventScope, event_window
from zeekagent.adapters.storage.api.execution_reads import (
    execution_query,
    read_execution_collection,
)
from zeekagent.adapters.storage.api.pagination import MessageSnapshot, Paginator
from zeekagent.adapters.storage.api.run_repository import read_run, read_run_collection
from zeekagent.adapters.storage.api.transactions import Database, Transaction
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import RunInput, RunQuestion, RunSnapshot


class RunSnapshotService:
    def __init__(self, database: Database, *, page_size: int = 100) -> None:
        self.database = database
        self.paginator = Paginator(database)
        self.page_size = page_size

    async def capture(self, run_id: str) -> RunSnapshot:
        async with self.database.transaction() as transaction:
            await expire_approvals(transaction)
            run = await read_run(transaction.connection, run_id)

            async def approvals(reader: Transaction) -> list[dict[str, JsonValue]]:
                return await read_approvals(reader, run_id=run_id)

            approval_page = await self.paginator.page_in_transaction(
                transaction,
                approval_query(run_id=run_id),
                approvals,
                limit=self.page_size,
            )

            messages = MessageSnapshot(run.session_id)
            page = await self.paginator.page_in_transaction(
                transaction,
                messages.query(),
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
