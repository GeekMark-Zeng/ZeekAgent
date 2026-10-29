"""Join native checkpoint transactions before propagating task cancellation."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextlib import nullcontext
from typing import Any

import aiosqlite
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import ChannelVersions, Checkpoint, CheckpointMetadata
from langgraph.checkpoint.serde.base import SerializerProtocol
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from zeekagent.modules.contracts.api.cleanup import complete_cleanup
from zeekagent.modules.storage.internal.persistence.agent_task_leases import (
    TaskLease,
    fenced_worker_error,
)
from zeekagent.modules.storage.internal.persistence.transactions import Database


class ManagedSqliteSaver(AsyncSqliteSaver):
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
            if lease is not None and self._business is None:
                raise RuntimeError("Task checkpoint fencing requires the business writer gate.")
            guard = (
                self._business.native_checkpoint_write()
                if self._business is not None
                else nullcontext()
            )
            async with guard, self._mutation_lock:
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
        native = super().aput
        return await self._settle(lambda: native(config, checkpoint, metadata, new_versions))

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        native = super().aput_writes
        await self._settle(lambda: native(config, writes, task_id, task_path))

    async def aput_fenced(
        self,
        lease: TaskLease,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        native = super().aput
        return await self._settle(
            lambda: native(config, checkpoint, metadata, new_versions), lease=lease
        )

    async def aput_writes_fenced(
        self,
        lease: TaskLease,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        native = super().aput_writes
        await self._settle(lambda: native(config, writes, task_id, task_path), lease=lease)

    async def adelete_thread(self, thread_id: str) -> None:
        native = super().adelete_thread
        await self._settle(lambda: native(thread_id))
