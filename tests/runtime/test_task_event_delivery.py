"""Waiting and model-boundary delivery share one checkpointed event cursor."""

from types import MethodType, SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import ToolMessage
from langgraph.runtime import Runtime

from tests.runtime.task_security_support import candidate, delivered
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_coordinator import (
    AgentTaskCoordinator,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    AgentTaskTools,
    TaskWaitInput,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_mailbox import (
    TaskEventsMiddleware,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)


@pytest.mark.asyncio
async def test_waited_event_is_not_delivered_again_before_model(pipeline):
    _, task = await candidate(pipeline, "a.py")
    await delivered(pipeline, task)
    parent = pipeline.parent
    facade = SimpleNamespace(
        repository=pipeline.repository,
        coordinator=AgentTaskCoordinator(
            pipeline.repository, AsyncMock(), run_id=task.run_id, generation=task.generation
        ),
    )
    parent.catalog.register(
        name="wait_agent_tasks",
        description="Read actionable events.",
        args_schema=TaskWaitInput,
        handler=MethodType(AgentTaskTools.wait, facade),
    )
    token = parent.active_call.set(FileMutationCall("wait-events", tool_call_id="wait-events"))
    try:
        result = await parent.executor("wait_agent_tasks")(after_cursor=0, timeout_seconds=0)
    finally:
        parent.active_call.reset(token)
    message = (
        result
        if isinstance(result, ToolMessage)
        else ToolMessage(content=result, tool_call_id="wait-events", name="wait_agent_tasks")
    )
    update = await TaskEventsMiddleware(pipeline.repository).abefore_model(
        {"task_event_cursor": 0, "messages": [message]}, Runtime()
    )
    assert update is not None and update["task_event_cursor"] > 0
    assert update.get("messages", []) == []
