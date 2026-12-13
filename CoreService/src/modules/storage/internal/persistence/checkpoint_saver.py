"""Join native checkpoint transactions before propagating task cancellation."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextlib import nullcontext
from typing import Any

import aiosqlite
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import ChannelVersions, Checkpoint, CheckpointMetadata
from langgraph.checkpoint.serde.base import SerializerProtocol

from zeekagent.modules.contracts.api.cleanup import complete_cleanup
from zeekagent.modules.storage.internal.persistence.agent_task_leases import (
    TaskLease,
    fenced_worker_error,
)
from zeekagent.modules.storage.internal.persistence.checkpoint_io import PayloadSqliteSaver
from zeekagent.modules.storage.internal.persistence.transactions import Database


class ManagedSqliteSaver(PayloadSqliteSaver):
    def __init__(self, conn: aiosqlite.Connection, *, serde: SerializerProtocol | None = None):
        super().__init__(conn, serde=serde)
        self._mutation_lock = asyncio.Lock()
        self._business: Database | None = None

    def bind_business(self, database: Database) -> None:
        self._business = database

    async def _settle[T](
        self, work: Callable[[], Awaitable[T]], *, lease: TaskLease | None = None
    ) -> T:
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
                try:
                    if lease is not None:
                        # The business ledger and native saver share one SQLite database.
                        # Fence on this connection so ownership and checkpoint writes are atomic.
                        await self.conn.execute("BEGIN IMMEDIATE")
                        async with self.conn.execute(
                            "SELECT owner, token FROM zeek_agent_task_leases WHERE task_id = ?",
                            (lease.task_id,),
                        ) as cursor:
                            current = await cursor.fetchone()
                        if current is None or tuple(current) != (lease.owner, lease.token):
                            raise fenced_worker_error()
                    return await work()
                except BaseException:
                    await self.conn.rollback()
                    raise

        return await complete_cleanup(perform())

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await self._settle(lambda: self._put_payload(config, checkpoint, metadata))

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await self._settle(lambda: self._write_payloads(config, writes, task_id, task_path))

    async def aput_fenced(
        self,
        lease: TaskLease,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await self._settle(
            lambda: self._put_payload(config, checkpoint, metadata), lease=lease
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
            lambda: self._write_payloads(config, writes, task_id, task_path), lease=lease
        )

    async def adelete_thread(self, thread_id: str) -> None:
        await self._settle(lambda: self._delete_payload_thread(thread_id))
