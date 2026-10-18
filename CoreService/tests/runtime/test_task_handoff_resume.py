"""Original developers retain their history while switching through primary execution."""

import asyncio
import hashlib
import json
from pathlib import Path

from tests.integrations.test_models import chat_stream
from tests.runtime.background_runs import finish_background_run
from tests.runtime.delivery_streams import delivery_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.application.mode_handoffs import ModeSwitchService
from zeekagent.domain.mode_handoffs import RunModeSwitch
from zeekagent.persistence.agent_task_repository import AgentTaskRepository


async def test_ultra_deep_ultra_resumes_original_developer_history_on_current_files(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", "ultrabuild")
    copy, *_ = await services(execution, session)
    owned = Path(copy.root_path) / "owned.txt"
    owned.write_text("original")
    source = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, source.development_id)
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    child_boundary, child_release = asyncio.Event(), asyncio.Event()
    deep_boundary, deep_release = asyncio.Event(), asyncio.Event()
    phase = "first"
    child_calls = deep_calls = 0
    resumed_history = []

    async def respond(payload):
        nonlocal child_calls, deep_calls
        text = json.dumps(payload["messages"])
        child = "Do not assume access to the parent conversation" in text
        if child:
            child_calls += 1
            if child_calls == 1:
                return tool_stream([("read_file", {"path": "owned.txt"})])
            if child_calls == 2:
                child_boundary.set()
                await asyncio.wait_for(child_release.wait(), 20)
                return tool_stream(
                    [
                        (
                            "write_file",
                            {
                                "path": "owned.txt",
                                "content": "obsolete",
                                "expected_digest": "sha256:"
                                + hashlib.sha256(b"original").hexdigest(),
                            },
                        )
                    ]
                )
            if child_calls == 3:
                resumed_history.append(text)
                assert "original" in text and "do not replay" in text.lower()
                return tool_stream([("read_file", {"path": "owned.txt"})])
            assert "primary update" in text
            return delivery_stream(evidence="Read and retained the primary agent's correct value.")
        if phase == "deep":
            deep_calls += 1
            if deep_calls == 1:
                return tool_stream([("read_file", {"path": "owned.txt"})])
            if deep_calls == 2:
                return tool_stream(
                    [
                        (
                            "write_file",
                            {
                                "path": "owned.txt",
                                "content": "primary update",
                                "expected_digest": "sha256:"
                                + hashlib.sha256(b"original").hexdigest(),
                            },
                        )
                    ]
                )
            deep_boundary.set()
            await asyncio.wait_for(deep_release.wait(), 20)
            return chat_stream()
        tasks = await repository.list()
        if not tasks:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Update the owned file",
                            "writable_paths": ["owned.txt"],
                            "acceptance_criteria": ["Keep the correct value"],
                            "title": "Focused task",
                            "purpose": "implementation",
                        },
                    )
                ]
            )
        task = tasks[0]
        if phase == "last" and task.status == "blocked":
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "resume",
                            "message": "Inspect primary updates",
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
        return tool_stream([("wait_agent_tasks", {"timeout_seconds": 0.1})])

    async def switch(identifier, mode, release, worker):
        current = await runs.get(identifier)
        await service.request(
            identifier,
            RunModeSwitch(
                expected_version=current.version,
                expected_generation=current.generation,
                target_mode=mode,
            ),
            current.version,
            "to-" + mode,
        )
        release.set()
        await asyncio.wait_for(worker, 20)
        async with asyncio.timeout(20):
            while True:
                changed = runs.database.events_committed
                if (await runs.get(identifier)).status != "running":
                    break
                await changed.wait()
        assert (await runs.get(identifier)).status == "paused"
        await service.advance(identifier)
        result = await service.get(identifier)
        assert result.status == "completed", result
        return await runs.get(result.target_run_id)

    transport(execution, respond)
    worker = asyncio.create_task(driver.execute(await runs.claim("first")))
    await asyncio.wait_for(child_boundary.wait(), 20)
    original_task = (await repository.list())[0]
    target = await switch(source.id, "deepbuild", child_release, worker)
    assert owned.read_text() == "original"
    phase = "deep"
    worker = asyncio.create_task(driver.execute(await runs.claim("deep")))
    await asyncio.wait_for(deep_boundary.wait(), 20)
    assert owned.read_text() == "primary update"
    last = await switch(target.id, "ultrabuild", deep_release, worker)
    phase = "last"
    await asyncio.wait_for(driver.execute(await runs.claim("last")), 20)
    await finish_background_run(runs, driver, last.id)
    assert (await runs.get(last.id)).status == "succeeded"
    completed = (await repository.list())[0]
    assert completed.id == original_task.id and completed.status == "accepted"
    assert completed.invocation_id != original_task.invocation_id
    assert owned.read_text() == "primary update"
    assert len(resumed_history) == 1
