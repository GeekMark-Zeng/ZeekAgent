"""A parent that has no independent work sleeps durably instead of polling a model."""

import asyncio
import json

from tests.integration.test_models import chat_stream
from tests.runtime.background_runs import finish_background_run
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
    RunCollectionService,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)


async def test_parent_waits_for_children_without_a_user_question_or_repeated_model_calls(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    release = asyncio.Event()
    parent_returned = asyncio.Event()
    parent_calls = 0

    async def respond(payload):
        nonlocal parent_calls
        child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        if child:
            await release.wait()
            return chat_stream()
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Inspect an independent interface",
                            "acceptance_criteria": ["Return supported interface findings"],
                            "title": "researcher",
                            "purpose": "analysis",
                        },
                    )
                ]
            )
        parent_returned.set()
        return chat_stream()

    transport(execution, respond)
    runner = asyncio.create_task(driver.execute(await runs.claim("async-parent")))
    try:
        await asyncio.wait_for(parent_returned.wait(), 20)
        await asyncio.wait_for(asyncio.shield(runner), 2)
        current = await runs.get(accepted.id)
        assert current.status == "running"
        assert current.awaiting_children
        assert parent_calls == 2
        questions = await RunCollectionService(runs.database).page(
            current.id, "questions", limit=50, cursor=None, snapshot_cursor=None
        )
        assert not questions.items
    finally:
        release.set()
        if not runner.done():
            runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
        if hasattr(driver, "task_scheduler"):
            await driver.task_scheduler.close()


async def test_generic_tasks_share_durable_task_execution(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, accepted.development_id)
    children = 0
    parents = 0

    async def respond(payload):
        nonlocal children, parents
        if "Do not assume access to the parent conversation" in str(payload["messages"][0]):
            children += 1
            return chat_stream()
        parents += 1
        if parents == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Inspect the interface",
                            "title": "researcher",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            )
        tasks = await repository.list()
        assert len(tasks) == 1, "Both execution modes must use the same durable task channel."
        task = tasks[0]
        if task.status == "succeeded":
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "accept",
                        },
                    )
                ]
            )
        if task.status != "accepted":
            cursor = (await repository.events(0))["cursor"]
            return tool_stream(
                [
                    (
                        "wait_agent_tasks",
                        {
                            "after_cursor": cursor,
                            "timeout_seconds": 1,
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    try:
        await asyncio.wait_for(driver.execute(await runs.claim("shared-task-core")), 30)
        await finish_background_run(runs, driver, accepted.id)
        assert children == 1
        assert len(await repository.list()) == 1
        assert (await repository.list())[0].status == "accepted"
        assert (await runs.get(accepted.id)).status == "succeeded"
    finally:
        if hasattr(driver, "task_scheduler"):
            await driver.task_scheduler.close()


async def test_admitted_task_reads_current_main_implementation(execution, tmp_path):
    from tests.runtime.task_responses import settle_tasks

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    parents = 0
    observed = []

    async def respond(payload):
        nonlocal parents
        if "Do not assume access to the parent conversation" in str(payload["messages"][0]):
            results = [item for item in payload["messages"] if item["role"] == "tool"]
            if not results:
                return tool_stream([("read_file", {"path": "implementation.txt"})])
            observed.append(str(results))
            return chat_stream()
        parents += 1
        if parents == 1:
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "implementation.txt",
                            "content": "current implemented behavior",
                        },
                    )
                ]
            )
        if parents == 2:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Read implementation.txt and report its content",
                            "title": "Inspect the implementation",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return the bounded assigned result."],
                        },
                    )
                ]
            )
        return await settle_tasks(execution, payload)

    transport(execution, respond)
    try:
        await asyncio.wait_for(driver.execute(await runs.claim("current-report-baseline")), 30)
        await finish_background_run(runs, driver, accepted.id)
        assert len(observed) == 1
        assert "current implemented behavior" in observed[0]
        assert (await runs.get(accepted.id)).status == "succeeded"
    finally:
        if hasattr(driver, "task_scheduler"):
            await driver.task_scheduler.close()
