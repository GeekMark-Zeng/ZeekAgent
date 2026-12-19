"""Ending a conversation preserves confirmed private work and task file ownership."""

import asyncio
import json

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.file_ownership import records
from zeekagent.domain.runs import RunInputCreate
from zeekagent.service.internal.runtime.dispatcher import RunDispatcher


async def test_finish_settles_child_without_repeating_writes_or_transferring_files(
    execution, tmp_path
):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    accepted = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, accepted.development_id)
    written = asyncio.Event()
    never_release = asyncio.Event()
    child_calls = parent_calls = 0

    async def respond(payload):
        nonlocal child_calls, parent_calls
        if "Do not assume access to the parent conversation" in json.dumps(payload["messages"][0]):
            child_calls += 1
            if child_calls == 1:
                return tool_stream([("write_file", {"path": "child.txt", "content": "saved work"})])
            written.set()
            await never_release.wait()
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Create child.txt",
                            "writable_paths": ["child.txt"],
                            "acceptance_criteria": ["Keep the file content"],
                            "title": "Focused task",
                            "purpose": "implementation",
                        },
                    )
                ]
            )
        if parent_calls == 2:
            await written.wait()
            await never_release.wait()
        assert not payload.get("tools")
        return chat_stream()

    transport(execution, respond)
    dispatcher = RunDispatcher(runs, driver, max_workers=1)
    try:
        await dispatcher.start()
        async with asyncio.timeout(15):
            await written.wait()
        (original,) = await repository.list()
        current = await runs.get(accepted.id)
        await RunInputService(runs.database).submit(
            current.id,
            RunInputCreate(
                kind="steer",
                expected_generation=current.generation,
                input={"content_blocks": [{"type": "text", "text": "Finish with this version."}]},
            ),
            current.version,
            "finish-children",
        )
        async with asyncio.timeout(15):
            while True:
                changed = runs.database.events_committed
                final = await runs.get(accepted.id)
                if final.status in {"succeeded", "failed", "recovery_required", "cancelled"}:
                    break
                await changed.wait()
        assert final.status == "succeeded"
        (settled,) = await repository.list()
        assert settled.id == original.id and settled.status == "cancelled"
        assert not (root / "child.txt").exists()
        (operation,) = await effect_rows(runs, accepted.id)
        assert operation["status"] == "succeeded"
        _, content = await ArtifactService(runs.database, driver.settings).content(
            operation["result"]["after_file_artifact_id"]
        )
        assert content == b"saved work"
        assert child_calls == 2 and parent_calls == 3
        async with runs.database.engine.connect() as connection:
            owners = await records(connection, accepted.development_id, root)
        assert {item["task_id"] for item in owners} == {original.id}
        assert not driver.task_scheduler.has_workers(accepted.id)
    finally:
        await dispatcher.stop()
