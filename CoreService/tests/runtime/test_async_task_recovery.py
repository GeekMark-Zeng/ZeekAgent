"""Service-owned children retain completed writes across restart and subsequent dispatch."""

import asyncio
import json

from sqlalchemy import select

from tests.integrations.test_models import chat_stream
from tests.runtime.delivery_streams import delivery_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.domain.runs import RunCancel
from zeekagent.modules.agent.internal.engines.langgraph.driver import RunDriver
from zeekagent.modules.service.internal.runtime.dispatcher import RunDispatcher
from zeekagent.modules.storage.internal.persistence.agent_task_leases import TaskLeaseStore
from zeekagent.modules.storage.internal.persistence.agent_task_repository import AgentTaskRepository
from zeekagent.modules.storage.internal.persistence.execution_repository import get_invocation
from zeekagent.modules.storage.internal.persistence.operation_tables import operations


async def test_restart_retains_child_write_then_resumed_main_dispatches_another_original_task(
    execution, tmp_path
):
    runs, driver, *_ = execution
    project = tmp_path / "project"
    session = await workspace_session(
        execution,
        project,
    )
    accepted = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, accepted.development_id)
    written = asyncio.Event()
    restarted = False
    children = []

    async def respond(payload):
        child = "Do not assume access to the parent conversation" in json.dumps(
            payload["messages"][0]["content"]
        )
        if child:
            text = json.dumps(payload["messages"])
            filename = "second.txt" if "Create second.txt" in text else "first.txt"
            results = [message for message in payload["messages"] if message["role"] == "tool"]
            if not results:
                if filename == "second.txt":
                    context = "\n".join(str(message["content"]) for message in payload["messages"])
                    first = next(
                        task
                        for task in await repository.list()
                        if task.contract.writable_paths == ["first.txt"]
                    )
                    assert "Accepted direct dependencies" in context
                    assert f'"task_id":"{first.id}"' in context
                    assert '"summary":"Hello"' in context
                children.append(filename)
                return tool_stream([("write_file", {"path": filename, "content": filename})])
            if filename == "first.txt" and not restarted:
                written.set()
                await asyncio.Event().wait()
            return delivery_stream(evidence=f"Created {filename} exactly once.")
        tasks = await repository.list()
        for task in tasks:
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
        if not tasks or len(tasks) == 1 and tasks[0].status == "accepted":
            filename = "first.txt" if not tasks else "second.txt"
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Create " + filename,
                            "acceptance_criteria": ["Write the assigned file exactly once"],
                            "writable_paths": [filename],
                            "depends_on": [tasks[0].id] if tasks else [],
                            "title": "developer",
                            "purpose": "implementation",
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("before-restart")), 45)
    await asyncio.wait_for(written.wait(), 20)
    initial = (await repository.list())[0]
    assert not project.joinpath("first.txt").exists()
    candidate = driver.settings.data_dir / "task-workspaces" / initial.id / "first.txt"
    assert candidate.read_text() == "first.txt"
    assert (await runs.get(accepted.id)).awaiting_children
    await driver.task_scheduler.close()
    assert (await runs.get(accepted.id)).status == "recovery_required"
    restarted = True
    replacement = RunDriver(
        runs,
        driver.connections,
        driver.settings,
        driver.credentials,
        factory_builder=driver.factory_builder,
    )
    dispatcher = RunDispatcher(runs, replacement, max_workers=1)
    try:
        await dispatcher.start()
        async with asyncio.timeout(60):
            while True:
                changed = runs.database.events_committed
                if (await runs.get(accepted.id)).status in {"succeeded", "failed"}:
                    break
                await changed.wait()
        tasks = await repository.list()
        assert (await runs.get(accepted.id)).status == "succeeded", tasks
        assert {task.contract.writable_paths[0] for task in tasks} == {"first.txt", "second.txt"}
        first = next(task for task in tasks if task.id == initial.id)
        assert first.status == "accepted"
        assert first.execution_epoch == initial.execution_epoch + 1
        assert children == ["first.txt", "second.txt"]
        assert project.joinpath("first.txt").read_text() == "first.txt"
        assert project.joinpath("second.txt").read_text() == "second.txt"
        async with runs.database.engine.connect() as connection:
            writes = list(
                await connection.scalars(
                    select(operations.c.snapshot_json).where(
                        operations.c.run_id == accepted.id,
                        operations.c.status == "succeeded",
                    )
                )
            )
        assert (
            len(
                [
                    value
                    for value in writes
                    if value["normalized_action"].get("tool") == "write_file"
                ]
            )
            == 2
        )
    finally:
        await dispatcher.stop()


async def test_waiting_parent_releases_the_only_dispatcher_slot_and_stop_settles_its_child(
    execution, tmp_path
):
    runs, driver, independent_session, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    first = await accept(runs, session, "background")
    second = await accept(runs, independent_session, "independent")
    child_started = asyncio.Event()
    never_release = asyncio.Event()
    parent_calls = 0

    async def respond(payload):
        nonlocal parent_calls
        if "Do not assume access to the parent conversation" in json.dumps(payload["messages"][0]):
            child_started.set()
            await never_release.wait()
            return chat_stream()
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Investigate an independent interface",
                            "acceptance_criteria": ["Return the supported facts"],
                            "title": "researcher",
                            "purpose": "analysis",
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    dispatcher = RunDispatcher(runs, driver, max_workers=1)
    try:
        await dispatcher.start()
        async with asyncio.timeout(45):
            while True:
                changed = runs.database.events_committed
                if (await runs.get(second.id)).status == "succeeded":
                    break
                await changed.wait()
        assert child_started.is_set()
        current = await runs.get(first.id)
        assert current.status == "running" and current.awaiting_children
        assert first.id not in dispatcher.workers
        assert driver.task_scheduler.has_workers(first.id)
        await runs.cancel(
            first.id,
            RunCancel(expected_version=current.version, expected_generation=current.generation),
            current.version,
            "stop-background",
        )
        await driver.task_scheduler.notify(first.id)
        async with asyncio.timeout(10):
            while True:
                changed = runs.database.events_committed
                if (await runs.get(first.id)).status == "cancelled":
                    break
                await changed.wait()
        task = (await AgentTaskRepository(runs.database, first.development_id).list())[0]
        assert task.status == "cancelled"
        assert not driver.task_scheduler.has_workers(first.id)
        assert not never_release.is_set()
    finally:
        await dispatcher.stop()


async def test_late_child_finalization_does_not_seal_the_replacement_invocation(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, accepted.development_id)
    started, finish = asyncio.Event(), asyncio.Event()
    parents = 0

    async def respond(payload):
        nonlocal parents
        if "Do not assume access to the parent conversation" in json.dumps(payload["messages"][0]):
            started.set()
            await finish.wait()
            return chat_stream()
        parents += 1
        if parents == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Inspect the interface",
                            "acceptance_criteria": ["Return evidence"],
                            "title": "researcher",
                            "purpose": "analysis",
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("late-child")), 40)
    await asyncio.wait_for(started.wait(), 10)
    task = (await repository.list())[0]
    coordinator = driver.task_scheduler.entries[accepted.id].coordinator
    previous = coordinator.held_leases[task.id]
    replacement = TaskLeaseStore(runs.database, "replacement-worker")
    await driver.task_scheduler.leases.release(task.id, previous.token)
    new_lease = await replacement.acquire(task.id)
    checkpoint_config = {"configurable": {"thread_id": "agent-task:" + task.id}}
    previous_checkpoint = await driver.connections.saver.aget_tuple(checkpoint_config)
    try:
        finish.set()
        await asyncio.wait_for(coordinator.workers[task.id], 10)
        async with runs.database.engine.connect() as connection:
            invocation = await get_invocation(connection, task.invocation_id)
        assert invocation.status == "running"
        latest_checkpoint = await driver.connections.saver.aget_tuple(checkpoint_config)
        assert latest_checkpoint.checkpoint == previous_checkpoint.checkpoint
        assert latest_checkpoint.pending_writes == previous_checkpoint.pending_writes
        assert (await repository.get(task.id)).status == "running"
        assert await replacement.valid(task.id, new_lease.token)
    finally:
        await replacement.release(task.id, new_lease.token)
        current = await repository.get(task.id)
        await coordinator.cancel(task.id, current.revision)
        await driver.task_scheduler.close()
