"""Bind a model request to its owner before acquiring the database writer."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy import select

from zeekagent.domain.contexts import Context
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.execution import Invocation
from zeekagent.domain.runs import RunConfiguration
from zeekagent.modules.contracts.api.cleanup import complete_cleanup
from zeekagent.modules.storage.internal.application.execution import ExecutionJournal
from zeekagent.modules.storage.internal.application.message_streams import MessageStreams
from zeekagent.modules.storage.internal.persistence.execution_tables import invocations
from zeekagent.modules.storage.internal.persistence.run_tables import config_snapshots, runs
from zeekagent.modules.storage.internal.persistence.transactions import Database, Transaction


@dataclass(frozen=True, slots=True)
class ModelOwner:
    invocation_id: str
    run_id: str
    generation: int
    config_id: str
    configuration: RunConfiguration

    def check(self, invocation: Invocation, config_id: str) -> None:
        if (
            self.invocation_id != invocation.id
            or self.run_id != invocation.run_id
            or self.generation != invocation.generation
            or self.config_id != config_id
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The model input owner changed during capture.", 409
            )


@dataclass(frozen=True, slots=True)
class ModelReceipt:
    attempt_id: str
    message_id: str | None


type StoreInput = Callable[[Transaction, str, ModelOwner | None], Awaitable[Context]]


@dataclass(slots=True)
class ModelRegistration:
    journal: ExecutionJournal
    streams: MessageStreams | None
    owner: ModelOwner
    execution_key: str
    parent_attempt_id: str | None
    source_ids: list[str]
    receipt: ModelReceipt | None = field(init=False, default=None)

    @classmethod
    async def prepare(
        cls,
        journal: ExecutionJournal,
        invocation_id: str,
        execution_key: str,
        *,
        streams: MessageStreams | None,
        parent_attempt_id: str | None,
        source_ids: list[str],
    ) -> "ModelRegistration":
        # Only immutable configuration is prepared outside the write. Task bindings and
        # dispatch eligibility remain live reads inside the publication transaction.
        async with journal.database.engine.connect() as connection:
            row = (
                await connection.execute(
                    select(
                        invocations.c.run_id,
                        invocations.c.generation,
                        config_snapshots.c.id,
                        config_snapshots.c.snapshot_json,
                    )
                    .join_from(invocations, runs, invocations.c.run_id == runs.c.id)
                    .join(config_snapshots, config_snapshots.c.id == runs.c.config_snapshot_id)
                    .where(invocations.c.id == invocation_id)
                )
            ).one_or_none()
        if row is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Invocation not found.", 404)
        owner = ModelOwner(
            invocation_id,
            row.run_id,
            row.generation,
            row.id,
            RunConfiguration.model_validate(row.snapshot_json),
        )
        return cls(journal, streams, owner, execution_key, parent_attempt_id, source_ids)

    async def publish(
        self, database: Database, model_ref: str | None, store: StoreInput
    ) -> Context:
        if self.journal.database is not database or (
            self.streams is not None and self.streams.database is not database
        ):
            raise ValueError("The model registration must use one database.")

        async def persist() -> Context:
            async with database.transaction() as tx:
                attempt = await self.journal.begin_attempt(
                    self.owner.invocation_id,
                    self.execution_key,
                    kind="model",
                    parent_attempt_id=self.parent_attempt_id,
                    model_ref=model_ref,
                    transaction=tx,
                )
                context = await store(tx, attempt.id, self.owner)
                message = (
                    await self.streams.open(attempt.id, source_ids=self.source_ids, transaction=tx)
                    if self.streams is not None
                    else None
                )
            self.receipt = ModelReceipt(attempt.id, message.id if message else None)
            return context

        return await complete_cleanup(persist())

    async def cancelled(self, model_ref: str | None) -> None:
        if self.receipt is None:
            await complete_cleanup(
                self.journal.cancel_model_start(
                    self.owner.invocation_id,
                    self.execution_key,
                    generation=self.owner.generation,
                    parent_attempt_id=self.parent_attempt_id,
                    model_ref=model_ref,
                )
            )
