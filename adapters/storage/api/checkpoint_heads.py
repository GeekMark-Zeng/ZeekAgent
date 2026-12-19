"""Retrieve one current checkpoint per namespace without bypassing checkpointer fences."""

from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver, CheckpointTuple

from zeekagent.adapters.storage.internal.persistence.checkpoint_saver import ManagedSqliteSaver


async def namespace_heads(
    saver: BaseCheckpointSaver[Any], thread_id: str
) -> AsyncGenerator[CheckpointTuple, None]:
    if isinstance(saver, ManagedSqliteSaver):
        async with aclosing(saver.namespace_heads(thread_id)) as heads:
            async for point in heads:
                yield point
        return
    # Keep third-party savers and lease-bound wrappers on their own authorized read path.
    seen: set[str] = set()
    async for point in saver.alist({"configurable": {"thread_id": thread_id}}):
        namespace = point.config.get("configurable", {}).get("checkpoint_ns", "")
        if namespace not in seen:
            seen.add(namespace)
            yield point
