"""Join native checkpoint transactions before propagating task cancellation."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import aiosqlite
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import ChannelVersions, Checkpoint, CheckpointMetadata
from langgraph.checkpoint.serde.base import SerializerProtocol
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from zeekagent.runtime.cleanup import complete_cleanup


class ManagedSqliteSaver(AsyncSqliteSaver):
    def __init__(self, conn: aiosqlite.Connection, *, serde: SerializerProtocol | None = None):
        super().__init__(conn, serde=serde)
        self._mutation_lock = asyncio.Lock()

    async def _settle[T](self, work: Callable[[], Awaitable[T]]) -> T:
        async def perform() -> T:
            async with self._mutation_lock:
                try:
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

    async def adelete_thread(self, thread_id: str) -> None:
        native = super().adelete_thread
        await self._settle(lambda: native(thread_id))
