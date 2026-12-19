"""Fence every native task checkpoint and pending write on the shared SQLite transaction."""

from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)

from zeekagent.adapters.storage.internal.persistence.agent_task_leases import (
    TaskLease,
    fenced_worker_error,
)
from zeekagent.adapters.storage.internal.persistence.checkpoint_saver import ManagedSqliteSaver


class TaskLeaseCheckpointer(BaseCheckpointSaver[Any]):
    def __init__(self, saver: ManagedSqliteSaver, lease: TaskLease) -> None:
        super().__init__(serde=saver.serde)
        self.saver, self.lease = saver, lease

    @property
    def config_specs(self) -> list[Any]:
        return self.saver.config_specs

    def get_next_version(self, current: Any, channel: None) -> Any:
        return self.saver.get_next_version(current, channel)

    def require_thread(self, config: RunnableConfig) -> None:
        if config.get("configurable", {}).get("thread_id") != "agent-task:" + self.lease.task_id:
            raise fenced_worker_error()

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        self.require_thread(config)
        return await self.saver.aget_tuple(config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        if config is None:
            raise fenced_worker_error()
        self.require_thread(config)
        async for item in self.saver.alist(config, filter=filter, before=before, limit=limit):
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        self.require_thread(config)
        return await self.saver.aput_fenced(self.lease, config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        self.require_thread(config)
        await self.saver.aput_writes_fenced(self.lease, config, writes, task_id, task_path)
