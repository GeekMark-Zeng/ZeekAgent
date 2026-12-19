"""Recover incomplete execution journals without replaying effects or provider calls."""

from sqlalchemy import select, union, update

from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.continuation_tables import run_continuations
from zeekagent.adapters.storage.internal.persistence.conversation_tables import messages
from zeekagent.adapters.storage.internal.persistence.execution_repository import (
    execution_event,
    get_invocation,
)
from zeekagent.adapters.storage.internal.persistence.execution_tables import attempts, invocations
from zeekagent.adapters.storage.internal.persistence.history_queries import latest_message
from zeekagent.adapters.storage.internal.persistence.run_repository import run_record, run_row
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.models import Diagnostic

_streams = messages.join(invocations, messages.c.invocation_id == invocations.c.id)
_streaming = select(messages.c.id).select_from(_streams).where(messages.c.status == "streaming")
_unsealed = union(
    select(attempts.c.run_id).where(attempts.c.status == "running"),
    select(invocations.c.run_id).where(invocations.c.status == "running"),
    _streaming.with_only_columns(invocations.c.run_id),
    select(run_continuations.c.run_id).where(run_continuations.c.status == "claimed"),
)


class InterruptedExecutions:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.journal = ExecutionJournal(database)
        self.history = HistoryService(database)

    async def seal_on_startup(self) -> None:
        """Only the exclusive startup sweep may enumerate all unfinished runs."""
        async with self.database.engine.connect() as connection:
            identifiers = (await connection.scalars(_unsealed)).all()
        for identifier in identifiers:
            async with self.database.transaction() as tx:
                await self.seal(tx, identifier)

    async def seal(self, tx: Transaction, run_id: str) -> None:
        """The caller must hold the startup lock or fence this run's departed owner."""
        diagnostic = Diagnostic(
            code="worker_interrupted",
            severity="error",
            message="The previous worker exited without a confirmed attempt result.",
        )
        active = await tx.connection.scalars(
            select(attempts.c.id).where(attempts.c.run_id == run_id, attempts.c.status == "running")
        )
        for attempt_id in active:
            await self.journal.finish_attempt(
                attempt_id, "failed", error=diagnostic, transaction=tx
            )
        partials = (
            await tx.connection.scalars(_streaming.where(invocations.c.run_id == run_id))
        ).all()
        if partials:
            run = run_record(await run_row(tx.connection, run_id))
            for identifier in partials:
                message = await latest_message(tx.connection, identifier)
                assert message.invocation_id is not None
                invocation = await get_invocation(tx.connection, message.invocation_id)
                await self.history.update_message(
                    tx,
                    identifier,
                    message.content_blocks,
                    "superseded" if invocation.generation != run.generation else "failed",
                )
                await execution_event(
                    tx,
                    run,
                    invocation,
                    "message.failed",
                    {
                        "message_id": identifier,
                        "error": diagnostic.model_dump(mode="json"),
                        "effective_attempt_id": None,
                    },
                    message.attempt_id,
                )
        await tx.connection.execute(
            update(run_continuations)
            .where(run_continuations.c.run_id == run_id, run_continuations.c.status == "claimed")
            .values(status="consumed")
        )
        open_invocations = await tx.connection.scalars(
            select(invocations.c.id).where(
                invocations.c.run_id == run_id, invocations.c.status == "running"
            )
        )
        for invocation_id in open_invocations:
            await self.journal.finish_invocation(
                invocation_id, "failed", "The worker was interrupted.", transaction=tx
            )
