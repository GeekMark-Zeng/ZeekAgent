"""The main agent advertises and honors capacity for independent implementation tasks."""

import asyncio
import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.background_runs import finish_background_run
from tests.runtime.delivery_streams import delivery_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)


@pytest.mark.parametrize("capacity", [1, 3])
async def test_independent_developers_fill_available_slots_without_exceeding_them(
    execution, tmp_path, capacity
):
    runs, driver, _, _, config_path, config = execution
    config["settings"]["limits"] = {"subagents_per_run": capacity}
    config_path.write_text(json.dumps(config), encoding="utf-8")
    session = await workspace_session(execution, tmp_path / "project")
    run = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, run.development_id)
    release = asyncio.Event()
    slots_filled = asyncio.Event()
    started = set()
    observed = []
    descriptions = []

    async def respond(payload):
        child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        if child:
            context = json.dumps(payload["messages"])
            name = next(name for name in ("FIRST", "SECOND", "THIRD") if name in context)
            started.add(name)
            if len(started) == capacity:
                slots_filled.set()
            await release.wait()
            return delivery_stream(evidence="Inspected the bounded assignment.")
        tasks = await repository.list()
        if not tasks:
            exposed = next(
                tool["function"]
                for tool in payload["tools"]
                if tool["function"]["name"] == "start_agent_task"
            )
            descriptions.append(exposed["description"])
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": name,
                            "writable_paths": [name.lower() + ".txt"],
                            "acceptance_criteria": ["Inspect the bounded assignment"],
                            "title": "Focused task",
                            "purpose": "implementation",
                        },
                    )
                    for name in ("FIRST", "SECOND", "THIRD")
                ]
            )
        if not release.is_set():
            await asyncio.wait_for(slots_filled.wait(), 10)
            tasks = await repository.list()
            observed.append(
                {
                    status: sum(task.status == status for task in tasks)
                    for status in ("running", "queued")
                }
            )
            release.set()
        completed = next((task for task in tasks if task.status == "succeeded"), None)
        if completed is not None:
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": completed.id,
                            "expected_revision": completed.revision,
                            "action": "accept",
                        },
                    )
                ]
            )
        assert not any(task.status in {"failed", "unknown"} for task in tasks), tasks
        if all(task.status == "accepted" for task in tasks):
            return chat_stream()
        cursor = (await repository.events(0))["cursor"]
        return tool_stream([("wait_agent_tasks", {"after_cursor": cursor, "timeout_seconds": 5})])

    transport(execution, respond)
    try:
        await asyncio.wait_for(driver.execute(await runs.claim("parallel-dispatch")), 40)
        await finish_background_run(runs, driver, run.id)
        assert len(descriptions) == 1
        assert f"At most {capacity} child tasks run concurrently" in descriptions[0]
        assert (await runs.get(run.id)).status == "succeeded"
        assert observed == [{"running": capacity, "queued": 3 - capacity}]
        assert started == {"FIRST", "SECOND", "THIRD"}
        assert len(await repository.list()) == 3
    finally:
        release.set()
