"""Join native checkpoint transactions before propagating task cancellation."""

import asyncio
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing, nullcontext
from typing import Any

import aiosqlite
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import ChannelVersions, Checkpoint, CheckpointMetadata
from langgraph.checkpoint.serde.base import SerializerProtocol

from zeekagent.adapters.storage.internal.persistence.agent_task_leases import (
    TaskLease,
    fenced_worker_error,
)
from zeekagent.adapters.storage.internal.persistence.checkpoint_io import PayloadSqliteSaver
from zeekagent.adapters.storage.internal.persistence.checkpoint_payloads import checkpoint_io
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.ports.api.cleanup import complete_cleanup


class ManagedSqliteSaver(PayloadSqliteSaver):
    def __init__(
        self,
        conn: aiosqlite.Connection,
        *,
        serde: SerializerProtocol | None = None,
        listing_reader: aiosqlite.Connection | None = None,
    ):
        super().__init__(conn, serde=serde, listing_reader=listing_reader)
        self._mutation_lock = asyncio.Lock()
        self._business: Database | None = None

    def bind_business(self, database: Database) -> None:
        self._business = database

    async def _settle[T](
        self, work: Callable[[sqlite3.Connection], T], *, lease: TaskLease | None = None
    ) -> T:
        def mutate(db: sqlite3.Connection) -> T:
            if lease is not None:
                # Keep admission and mutation in one transaction on the same worker.
                db.execute("BEGIN IMMEDIATE").close()
                with closing(
                    db.execute(
                        "SELECT owner, token FROM zeek_agent_task_leases WHERE task_id = ?",
                        (lease.task_id,),
                    )
                ) as cursor:
                    current = cursor.fetchone()
                if current is None or tuple(current) != (lease.owner, lease.token):
                    raise fenced_worker_error()
            return work(db)

        def apply(db: sqlite3.Connection) -> T:
            # Settle the transaction on its owning thread before waking the loop.
            # No other writer can enter between the lease check, mutation and commit.
            try:
                result = mutate(db)
                db.commit()
                return result
            except BaseException:
                db.rollback()
                raise

        async def perform() -> T:
            await self.setup()
            if lease is not None and self._business is None:
                raise RuntimeError("Task checkpoint fencing requires the business writer gate.")
            guard = (
                self._business.native_checkpoint_write()
                if self._business is not None
                else nullcontext()
            )
            async with guard, self._mutation_lock, self.lock:
                return await checkpoint_io(self.conn, apply)

        return await complete_cleanup(perform())

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await self._settle(lambda db: self._put_payload(db, config, checkpoint, metadata))

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await self._settle(lambda db: self._write_payloads(db, config, writes, task_id, task_path))

    async def aput_fenced(
        self,
        lease: TaskLease,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await self._settle(
            lambda db: self._put_payload(db, config, checkpoint, metadata), lease=lease
        )

    async def aput_writes_fenced(
        self,
        lease: TaskLease,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await self._settle(
            lambda db: self._write_payloads(db, config, writes, task_id, task_path), lease=lease
        )

    async def adelete_thread(self, thread_id: str) -> None:
        await self._settle(lambda db: self._delete_payload_thread(db, thread_id))
