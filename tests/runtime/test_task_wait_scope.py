"""An explicit wait must not surface a different run or resubmit a full accepted report."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_task_mailbox import assignment
from tests.runtime.test_task_mailbox import repository as repository
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    AgentTaskTools,
    list_task_views,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.domain.harness import HarnessPolicy


def view(repository, pending):
    return SimpleNamespace(
        repository=repository,
        parent=SimpleNamespace(
            run=SimpleNamespace(id="run-two", generation=2),
            configuration=SimpleNamespace(harness=HarnessPolicy(mode="sim", source="draft")),
        ),
        coordinator=SimpleNamespace(pending=AsyncMock(return_value=pending)),
    )


async def event(repository, title, run, generation, text):
    previous = await assignment(repository, title + "-template")
    task = await repository.create(title, previous.contract, run, generation)
    return await repository.change(
        task.id, task.revision, status="succeeded", result={"summary": text}
    )


@pytest.mark.parametrize("seconds", [0, 30])
async def test_only_current_generation_events_are_waited_on(repository, seconds):
    await event(repository, "first", "run-one", 1, "old task")
    await event(repository, "other", "run-two", 1, "earlier generation")
    task = await event(repository, "current", "run-two", 2, "current result")
    result = await AgentTaskTools.wait(
        view(repository, [task]), FileMutationCall("wait"), {"timeout_seconds": seconds}
    )
    assert [e["task_id"] for e in result["events"]] == [task.id]
    assert result["needs_action"]


async def test_long_automatic_report_has_a_versioned_pointer_to_the_scoped_detail(repository):
    report = "Evidence " * 1600 + "remaining caveats"
    task = await event(repository, "long", "run-two", 2, report)
    result = await AgentTaskTools.wait(view(repository, [task]), FileMutationCall("wait"), {})
    (item,) = result["events"]
    assert item["revision"] == task.revision
    assert len(item["summary"]) <= 1024
    assert item["truncated"] is True
    assert (await list_task_views(repository, item["get_agent_tasks"]))["tasks"][0]["result"][
        "summary"
    ] == report


async def test_ready_wait_page_is_not_reread_without_an_interrupt(repository, monkeypatch):
    task = await event(repository, "short", "run-two", 2, "Ready")
    listing = AsyncMock(wraps=repository.events)
    monkeypatch.setattr(repository, "events", listing)
    result = await AgentTaskTools.wait(view(repository, []), FileMutationCall("wait"), {})
    assert [e["task_id"] for e in result["events"]] == [task.id]
    assert listing.await_count == 1
