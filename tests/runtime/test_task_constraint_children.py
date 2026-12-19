"""User scope changes preserve the original developer and its durable effects."""

import asyncio
import json

from tests.integration.test_models import chat_stream
from tests.runtime.background_runs import finish_background_run
from tests.runtime.delivery_streams import delivery_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import json_stream, with_steering
from tests.runtime.test_task_constraints import (
    answer_scope_question,
    is_scope_request,
    scope_decision,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.file_ownership import records
from zeekagent.adapters.storage.internal.persistence.task_constraints import read_scope, scope_id
from zeekagent.domain.runs import RunInputCreate


async def test_scope_pause_resumes_original_developer_without_old_dispatch(execution, tmp_path):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    accepted = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, accepted.development_id)
    child_ready = asyncio.Event()
    release_child = asyncio.Event()
    child_calls = parent_calls = analyses = 0

    async def respond(payload):
        nonlocal child_calls, parent_calls, analyses
        if is_scope_request(payload):
            analyses += 1
            if analyses == 1:
                return json_stream(
                    with_steering(payload, scope_decision(evidence="Stop modifying files."))
                )
            async with runs.database.engine.connect() as connection:
                state = await read_scope(connection, scope_id(accepted))
            return json_stream(
                scope_decision(
                    "release",
                    evidence="Only create child.txt and next.txt now.",
                    release_ids=[item.id for item in state.restrictions],
                    allow=[
                        {"kind": "file", "path": name, "operations": ["create"]}
                        for name in ("child.txt", "next.txt")
                    ],
                )
            )
        child = "Do not assume access to the parent conversation" in json.dumps(payload["messages"])
        if child:
            child_calls += 1
            if child_calls == 1:
                return tool_stream([("write_file", {"path": "child.txt", "content": "first"})])
            if child_calls == 2:
                child_ready.set()
                await asyncio.wait_for(release_child.wait(), 20)
                return tool_stream([("write_file", {"path": "next.txt", "content": "stale"})])
            if child_calls == 3:
                history = json.dumps(payload["messages"])
                assert "first" in history and "do not replay" in history.lower()
                return tool_stream([("write_file", {"path": "next.txt", "content": "fresh"})])
            return delivery_stream(
                evidence="Created both assigned files and preserved prior effects."
            )
        parent_calls += 1
        tasks = await repository.list()
        if not tasks:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Create child.txt and next.txt",
                            "writable_paths": ["child.txt", "next.txt"],
                            "acceptance_criteria": ["Create both files"],
                            "title": "Focused task",
                            "purpose": "implementation",
                        },
                    )
                ]
            )
        if parent_calls == 2:
            await asyncio.wait_for(child_ready.wait(), 20)
            current = await runs.get(accepted.id)
            await RunInputService(runs.database).submit(
                current.id,
                RunInputCreate(
                    kind="steer",
                    expected_generation=current.generation,
                    input={"content_blocks": [{"type": "text", "text": "Stop modifying files."}]},
                ),
                current.version,
                "pause-developer",
            )
            release_child.set()
            return chat_stream()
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
        if task.status in {"accepted", "blocked"}:
            return chat_stream()
        return tool_stream([("wait_agent_tasks", {"timeout_seconds": 0.1})])

    transport(execution, respond)
    try:
        await driver.execute(await runs.claim("scope-child"))
        await finish_background_run(runs, driver, accepted.id)
        paused = await runs.get(accepted.id)
        assert paused.status == "waiting_input"
        (task,) = await repository.list()
        assert task.status == "blocked" and task.result.get("constraint_suspended")
        candidate = driver.settings.data_dir / "task-workspaces" / task.id
        assert (candidate / "child.txt").read_text() == "first"
        assert not (root / "child.txt").exists()
        assert not (root / "next.txt").exists()
        async with runs.database.engine.connect() as connection:
            owned_before = await records(connection, accepted.development_id, root)
        assert {item["task_id"] for item in owned_before} == {task.id}
        await answer_scope_question(runs, driver, paused, "Only create child.txt and next.txt now.")
        await driver.execute(await runs.claim("scope-child-resume"))
        await finish_background_run(runs, driver, accepted.id)
        final = await runs.get(accepted.id)
        assert final.status == "succeeded", final.phases
        (resumed,) = await repository.list()
        assert resumed.id == task.id and resumed.status == "accepted"
        assert (root / "child.txt").read_text() == "first"
        assert (root / "next.txt").read_text() == "fresh"
        writes = [
            item
            for item in await effect_rows(runs, accepted.id)
            if item["normalized_action"].get("tool") == "write_file"
        ]
        assert len(writes) == 2
        async with runs.database.engine.connect() as connection:
            owned_after = await records(connection, accepted.development_id, root)
        assert {item["task_id"] for item in owned_after} == {task.id}
    finally:
        release_child.set()
        await driver.task_scheduler.close()
