"""Publish delivery after the child checkpoint, without model or token-level polling."""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from zeekagent.adapters.storage.api.agent_task_mailbox import AgentTaskMailbox
from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository


async def confirm_pending_messages(
    repository: AgentTaskRepository, saver: BaseCheckpointSaver[Any]
) -> None:
    mailbox = AgentTaskMailbox(repository)
    for task_id in await mailbox.pending_tasks():
        checkpoint = await saver.aget_tuple(
            {"configurable": {"thread_id": "agent-task:" + task_id}}
        )
        if checkpoint is None:
            continue
        cursor = checkpoint.checkpoint["channel_values"].get("task_message_cursor", 0)
        if isinstance(cursor, int) and cursor > 0:
            await mailbox.confirm(task_id, cursor, publish_event=True)
