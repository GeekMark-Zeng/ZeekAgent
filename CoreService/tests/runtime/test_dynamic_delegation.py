"""Native child graphs keep durable task identities while the main model coordinates events."""

import asyncio
import json
from pathlib import Path

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.background_runs import finish_background_run
from tests.runtime.developer_streams import developer_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.application.agents import AgentService
from zeekagent.application.resources import ResourceService
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.agents import AgentCreate
from zeekagent.domain.resources import SessionPatch
from zeekagent.persistence.agent_task_repository import AgentTaskRepository


@pytest.mark.parametrize("previous_status", ["succeeded", "blocked", "cancelled"])
@pytest.mark.parametrize("mode", ["ultrabuild", "deepbuild"])
async def test_modern_build_keeps_recovery_barrier_without_available_specialists(
    execution, tmp_path, previous_status, mode
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", "ultrabuild")
    previous = await accept(runs, session, "old-run")
    claimed = await runs.claim("old-worker")
    repository = AgentTaskRepository(runs.database, previous.development_id)
    task = await repository.create(
        "old-task",
        AgentTaskContract(
            task="Review the existing result",
            acceptance_criteria=["Explicitly accept the result"],
        ),
        previous.id,
        previous.generation,
    )
    await repository.change(task.id, task.revision, status=previous_status)
    await runs.finish(previous.id, claimed.generation, "succeeded")
    if mode == "deepbuild":
        resources = ResourceService(runs.database)
        current_session = await resources.get_session(session)
        await resources.update_session(session, SessionPatch(mode=mode), current_session.version)
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": mode,
                    "type": "main",
                    "extends": "builtin",
                    "sub_agents": [],
                },
            }
        ),
        "ultra-without-specialists",
    )
    parent_calls = 0

    async def respond(payload):
        nonlocal parent_calls
        parent_calls += 1
        assert parent_calls < 10, payload
        if parent_calls == 1:
            return chat_stream()
        exposed = {tool["function"]["name"] for tool in payload["tools"]}
        assert {"get_agent_tasks", "reply_agent_task", "wait_agent_tasks"} <= exposed
        if mode == "deepbuild":
            assert "start_agent_task" not in exposed
        if parent_calls == 2:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "agent": "developer",
                            "task": "Unavailable specialist must not start",
                            "acceptance_criteria": ["This attempt must be rejected"],
                        },
                    )
                ]
            )
        current = await repository.get(task.id)
        if parent_calls == 3 and mode == "deepbuild":
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": current.id,
                            "expected_revision": current.revision,
                            "action": "resume",
                            "message": "DeepBuild must reject restarting this developer",
                        },
                    )
                ]
            )
        if current.status == "accepted":
            return chat_stream()
        action = (
            "accept"
            if current.status == "succeeded"
            or current.result.get("main_takeover")
            or current.result.get("temporary_main")
            else "takeover"
        )
        return tool_stream(
            [
                (
                    "reply_agent_task",
                    {
                        "task_id": current.id,
                        "expected_revision": current.revision,
                        "action": action,
                    },
                )
            ]
        )

    transport(execution, respond)
    current = await accept(runs, session, "recovery-run")
    assert (await runs.configuration(current.id)).subagent_bindings == []
    await asyncio.wait_for(driver.execute(await runs.claim("recovery-worker")), 30)
    assert (await repository.get(task.id)).status == "accepted"
    assert (await runs.get(current.id)).status == "succeeded"
    assert len(await repository.list()) == 1
    assert (await repository.get(task.id)).execution_epoch == 0
    assert parent_calls >= 4


async def test_main_accepts_fast_native_child_before_slow_sibling_finishes(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", "ultrabuild")
    accepted = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, accepted.development_id)
    slow_release = asyncio.Event()
    accepted_early = []
    parent_calls = 0
    premature_final = False

    async def respond(payload):
        nonlocal parent_calls, premature_final
        child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        if child:
            context = json.dumps(payload["messages"])
            slow = "SLOW_DEVELOPER" in context
            if slow:
                await asyncio.wait_for(slow_release.wait(), 15)
            if not any(message["role"] == "tool" for message in payload["messages"]):
                name = "slow.txt" if slow else "fast.txt"
                return tool_stream([("write_file", {"path": name, "content": name})])
            return developer_stream(evidence="Created the assigned file.")
        parent_calls += 1
        assert parent_calls < 30, payload
        tasks = await repository.list()
        if not tasks:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": name,
                            "writable_paths": [path],
                            "acceptance_criteria": ["Create the assigned file"],
                        },
                    )
                    for name, path in [
                        ("SLOW_DEVELOPER", "slow.txt"),
                        ("FAST_DEVELOPER", "fast.txt"),
                    ]
                ]
            )
        if not premature_final:
            premature_final = True
            return chat_stream()
        fast = next(task for task in tasks if task.contract.task == "FAST_DEVELOPER")
        slow = next(task for task in tasks if task.contract.task == "SLOW_DEVELOPER")
        if fast.status == "accepted" and not slow_release.is_set():
            accepted_early.append(slow.status)
            slow_release.set()
        finished = next((task for task in tasks if task.status == "succeeded"), None)
        if finished is not None:
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": finished.id,
                            "expected_revision": finished.revision,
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
    await asyncio.wait_for(driver.execute(await runs.claim("dynamic")), 40)
    await finish_background_run(runs, driver, accepted.id)
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert accepted_early == ["running"]
    assert premature_final
    assert len(await repository.list()) == 2
    copy, _, _ = await services(execution, session)
    assert (Path(copy.root_path) / "fast.txt").read_text() == "fast.txt"
    assert (Path(copy.root_path) / "slow.txt").read_text() == "slow.txt"


async def test_blocked_native_child_resumes_its_checkpoint_and_original_invocation(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", "ultrabuild")
    run = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, run.development_id)
    blocked_invocations = []
    parent_calls = 0

    async def respond(payload):
        nonlocal parent_calls
        child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        if child:
            tools = [message for message in payload["messages"] if message["role"] == "tool"]
            if not tools:
                return tool_stream([("report_agent_blocked", {"message": "Which exact value?"})])
            if len(tools) == 1:
                assert "VALUE_FROM_COORDINATOR" in json.dumps(tools)
                return tool_stream([("write_file", {"path": "value.txt", "content": "correct"})])
            return developer_stream(evidence="Used the coordinator-provided value.")
        parent_calls += 1
        assert parent_calls < 20, payload
        tasks = await repository.list()
        if not tasks:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Wait for the exact value then write it",
                            "writable_paths": ["value.txt"],
                            "acceptance_criteria": ["Use the coordinator's provided value"],
                        },
                    )
                ]
            )
        task = tasks[0]
        if task.status == "blocked":
            blocked_invocations.append(task.invocation_id)
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "resume",
                            "message": "VALUE_FROM_COORDINATOR",
                        },
                    )
                ]
            )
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
        if task.status == "accepted":
            return chat_stream()
        assert task.status not in {"failed", "unknown"}, task
        return tool_stream(
            [
                (
                    "wait_agent_tasks",
                    {
                        "after_cursor": (await repository.events(0))["cursor"],
                        "timeout_seconds": 5,
                    },
                )
            ]
        )

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("resume-child")), 40)
    await finish_background_run(runs, driver, run.id)
    assert (await runs.get(run.id)).status == "succeeded"
    (task,) = await repository.list()
    assert task.execution_epoch == 2
    assert blocked_invocations == [task.invocation_id]
    copy, _, _ = await services(execution, session)
    assert (Path(copy.root_path) / "value.txt").read_text() == "correct"


async def test_main_takeover_can_publish_an_accepted_input_to_waiting_child(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", "ultrabuild")
    run = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, run.development_id)
    parent_calls = 0
    parent_wrote = False

    async def respond(payload):
        nonlocal parent_calls, parent_wrote
        child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        if child:
            if "UPSTREAM_ASSIGNMENT" in json.dumps(payload["messages"]):
                return tool_stream(
                    [("report_agent_blocked", {"message": "Main must implement this"})]
                )
            tools = [message for message in payload["messages"] if message["role"] == "tool"]
            if not tools:
                return tool_stream([("read_file", {"path": "upstream.txt"})])
            if len(tools) == 1:
                assert "ROOT_IMPLEMENTATION" in json.dumps(tools)
                return tool_stream(
                    [("write_file", {"path": "downstream.txt", "content": "used input"})]
                )
            return developer_stream(evidence="Read and consumed the accepted upstream input.")
        parent_calls += 1
        assert parent_calls < 30, payload
        tasks = await repository.list()
        if not tasks:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "UPSTREAM_ASSIGNMENT",
                            "writable_paths": ["upstream.txt"],
                            "acceptance_criteria": ["Provide a stable input"],
                        },
                    )
                ]
            )
        upstream = next(task for task in tasks if task.contract.task == "UPSTREAM_ASSIGNMENT")
        if len(tasks) == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "DOWNSTREAM_ASSIGNMENT",
                            "writable_paths": ["downstream.txt"],
                            "acceptance_criteria": ["Consume the accepted input"],
                            "depends_on": [upstream.id],
                        },
                    )
                ]
            )
        if upstream.status == "blocked":
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": upstream.id,
                            "expected_revision": upstream.revision,
                            "action": "takeover",
                        },
                    )
                ]
            )
        if upstream.result.get("main_takeover") and not parent_wrote:
            parent_wrote = True
            return tool_stream(
                [("write_file", {"path": "upstream.txt", "content": "ROOT_IMPLEMENTATION"})]
            )
        if upstream.status == "cancelled":
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": upstream.id,
                            "expected_revision": upstream.revision,
                            "action": "accept",
                        },
                    )
                ]
            )
        downstream = next(task for task in tasks if task.contract.task == "DOWNSTREAM_ASSIGNMENT")
        if downstream.status == "succeeded":
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": downstream.id,
                            "expected_revision": downstream.revision,
                            "action": "accept",
                        },
                    )
                ]
            )
        if all(task.status == "accepted" for task in tasks):
            return chat_stream()
        assert not any(task.status in {"failed", "unknown"} for task in tasks), tasks
        return tool_stream(
            [
                (
                    "wait_agent_tasks",
                    {
                        "after_cursor": (await repository.events(0))["cursor"],
                        "timeout_seconds": 5,
                    },
                )
            ]
        )

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("takeover-dependency")), 40)
    await finish_background_run(runs, driver, run.id)
    assert (await runs.get(run.id)).status == "succeeded"
    tasks = await repository.list()
    assert all(task.status == "accepted" for task in tasks)
    upstream = next(task for task in tasks if task.contract.task == "UPSTREAM_ASSIGNMENT")
    assert upstream.result["main_takeover"] is True
    assert upstream.execution_epoch == 1
    copy, _, _ = await services(execution, session)
    assert (Path(copy.root_path) / "upstream.txt").read_text() == "ROOT_IMPLEMENTATION"
    assert (Path(copy.root_path) / "downstream.txt").read_text() == "used input"
