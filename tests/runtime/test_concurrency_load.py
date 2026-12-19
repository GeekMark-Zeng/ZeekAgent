"""Opt-in load acceptance through real graphs, ownership, journals and checkpoints."""

import asyncio
import json
import os
import time
from pathlib import Path

import pytest
from sqlalchemy import event

from tests.integration.test_models import chat_stream
from tests.runtime.delivery_streams import delivery_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream, with_steering
from zeekagent.adapters.engines.langgraph.execution.internal.application.workspace_files import (
    WorkspaceFileService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.jobs import JobService
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.domain.resources import SessionCreate, WorkspaceCreate
from zeekagent.domain.runs import TurnCreate
from zeekagent.service.internal.runtime.dispatcher import RunDispatcher


@pytest.mark.skipif(os.environ.get("ZEEK_LOAD_TEST") != "1", reason="Opt-in concurrency acceptance")
async def test_five_runs_deliver_twenty_five_children_without_losing_results(execution, tmp_path):
    runs, driver, _, requests, config_path, config = execution
    config["settings"]["limits"] = {"subagents_per_run": 5, "concurrent_model_requests": 10}
    config_path.write_text(json.dumps(config), encoding="utf-8")
    driver.settings.working_copies.include = ["file.txt"]
    jobs = JobService(runs.database)
    copies = WorkspaceFileService(
        runs.database, driver.settings, jobs, ArtifactService(runs.database, driver.settings)
    )
    resources = ResourceService(runs.database, prepare_copy=copies.allocate)
    entries = {}
    for i in range(5):
        root = tmp_path / f"project-{i}"
        root.mkdir()
        (root / "file.txt").write_text(f"LOAD_TASK_{i}", encoding="utf-8")
        workspace = await resources.create_workspace(
            WorkspaceCreate(root_path=str(root)), f"workspace-{i}"
        )
        session = await resources.create_session(
            SessionCreate(
                workspace_id=workspace.body["id"],
                execution_mode="trusted_local",
                permission_level="full",
            ),
            f"session-{i}",
        )
        lease = await jobs.claim_next({"working_copy"})
        await jobs.finish(lease, "succeeded", result=await copies.execute(lease))
        accepted = await runs.create_turn(
            session.body["id"],
            TurnCreate(input={"content_blocks": [{"type": "text", "text": f"LOAD_TASK_{i}"}]}),
            f"run-{i}",
        )
        run = await runs.get(accepted.body["run_id"])
        entries[f"LOAD_TASK_{i}"] = (run, AgentTaskRepository(runs.database, run.development_id))
    active = peak = 0
    child_reads = set()
    reading = set()

    async def respond(payload):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.1)
            if "task_constraint" in json.dumps(payload.get("response_format", {})):
                return json_stream(with_steering(payload, decision("question")))
            context = json.dumps(payload["messages"])
            marker = next(key for key in entries if key in context)
            if "Do not assume access to the parent conversation" in context:
                task = next(
                    f"{marker}_CHILD_{i}" for i in range(5) if f"{marker}_CHILD_{i}" in context
                )
                if task not in reading:
                    reading.add(task)
                    return tool_stream([("read_file", {"path": "file.txt"})])
                assert any(
                    message.get("role") == "tool" and marker in json.dumps(message.get("content"))
                    for message in payload["messages"]
                ), payload["messages"][-1]
                child_reads.add(task)
                await asyncio.sleep(0.5)
                return delivery_stream(summary=task, evidence="Read the assigned fixed input file.")
            _, repository = entries[marker]
            tasks = await repository.list()
            if not tasks:
                return tool_stream(
                    [
                        (
                            "start_agent_task",
                            {
                                "task": f"{marker}_CHILD_{i}: inspect file.txt",
                                "title": f"Child {i}",
                                "purpose": "implementation",
                                "writable_paths": [f"part-{i}.txt"],
                                "acceptance_criteria": ["Inspect the assigned fixed file"],
                            },
                        )
                        for i in range(5)
                    ]
                )
            ready = [task for task in tasks if task.status == "succeeded"]
            if ready:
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
                        for task in ready
                    ]
                )
            assert not any(task.status in {"failed", "unknown"} for task in tasks), tasks
            if all(task.status == "accepted" for task in tasks):
                return chat_stream()
            cursor = (await repository.events(0))["cursor"]
            return tool_stream(
                [("wait_agent_tasks", {"after_cursor": cursor, "timeout_seconds": 5})]
            )
        finally:
            active -= 1

    transport(execution, respond)
    dispatcher = RunDispatcher(runs, driver, max_workers=5)
    started = time.perf_counter()
    database_connections = 0
    database_statements = 0
    lag = []
    slow_ticks = []
    finished = asyncio.Event()

    def connected(*_):
        nonlocal database_connections
        database_connections += 1

    def statement(*_):
        nonlocal database_statements
        database_statements += 1

    event.listen(runs.database.engine.sync_engine, "connect", connected)
    event.listen(runs.database.engine.sync_engine, "after_cursor_execute", statement)

    async def observe():
        while not finished.is_set():
            tick = time.perf_counter()
            await asyncio.sleep(0.02)
            lag.append(max(0, (time.perf_counter() - tick - 0.02) * 1000))
            if lag[-1] > 250:
                slow_ticks.append({"after_seconds": tick - started, "delay_ms": lag[-1]})

    monitor = asyncio.create_task(observe())
    try:
        await dispatcher.start()
        async with asyncio.timeout(180):
            while True:
                states = [await runs.get(run.id) for run, _ in entries.values()]
                if all(run.status == "succeeded" for run in states):
                    break
                assert not any(
                    run.status in {"failed", "paused", "recovery_required"} for run in states
                ), states
                await asyncio.sleep(0.1)
        outcomes = [await repository.list() for _, repository in entries.values()]
        assert all(
            len(tasks) == 5 and all(t.status == "accepted" for t in tasks) for tasks in outcomes
        )
        assert all(run.checkpoint_sync == "confirmed" for run in states)
        assert len(child_reads) == 25
        assert 2 <= peak <= 10
        report = {
            "seconds": time.perf_counter() - started,
            "model_calls": len(requests),
            "peak_model_calls": peak,
            "runs": 5,
            "accepted_children": len(child_reads),
            "loop_p95_ms": sorted(lag)[int(len(lag) * 0.95)],
            "loop_max_ms": max(lag),
            "slow_ticks": slow_ticks,
            "database_connections": database_connections,
            "database_statements": database_statements,
        }
        target = Path(__file__).parents[2] / ".dev/studio-client/reports/concurrency-2026-11-06"
        target.mkdir(parents=True, exist_ok=True)
        label = os.environ.get("ZEEK_LOAD_LABEL", "latest")
        assert label.replace("-", "").isalnum()
        (target / f"agent-{label}.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    finally:
        finished.set()
        await monitor
        await dispatcher.stop()
