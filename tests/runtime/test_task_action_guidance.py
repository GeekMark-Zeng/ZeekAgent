"""Settled tasks expose a useful next action instead of empty wait loops."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_agent_task_coordinator import contract
from tests.runtime.test_agent_task_coordinator import repository as repository
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_coordinator import (
    AgentTaskCoordinator,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    AgentTaskTools,
    task_view,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.domain.errors import ServiceError


async def test_blocked_acceptance_returns_current_actions_and_preserves_task(repository):
    task = await repository.create("blocked", contract("module"), "run-1", 1)
    task = await repository.change(task.id, task.revision, status="blocked")
    coordinator = AgentTaskCoordinator(repository, AsyncMock(), run_id="run-1", generation=1)
    with pytest.raises(ServiceError) as error:
        await coordinator.reply(task.id, task.revision, "accept", "Ready")
    assert error.value.details["allowed_actions"] == ["resume", "takeover"]
    assert error.value.details["task_status"] == "blocked"
    assert (await repository.get(task.id)).revision == task.revision
    assert task_view(task)["allowed_actions"] == ["resume", "takeover"]


async def test_waiting_on_settled_blockers_returns_the_required_coordination(repository):
    task = await repository.create("blocked", contract("module"), "run-1", 1)
    task = await repository.change(task.id, task.revision, status="blocked")
    cursor = (await repository.events(0, actionable=True))["cursor"]
    tools = SimpleNamespace(
        repository=repository,
        coordinator=SimpleNamespace(pending=AsyncMock(return_value=[task])),
    )
    result = await AgentTaskTools.wait(
        tools, FileMutationCall("wait"), {"after_cursor": cursor, "timeout_seconds": 30}
    )
    assert result["needs_action"] is True
    assert result["tasks"][0]["task_id"] == task.id
    assert result["tasks"][0]["allowed_actions"] == ["resume", "takeover"]
    assert result["events"] == []
