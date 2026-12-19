"""Terminal coordination and output failures cannot leave invisible active work."""

import asyncio
import json
from contextlib import asynccontextmanager

import httpx2
import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import invocation_records, transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_pipeline import ModulePipeline
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.event_projection import (
    GraphEventProjection,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.domain.errors import ErrorCode, ServiceError


async def test_child_output_finalization_failure_is_never_recorded_as_success(
    execution, tmp_path, monkeypatch
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, accepted.development_id)
    original = GraphEventProjection.finalize
    parent_calls = 0

    async def fail_child(projection, **kwargs):
        await original(projection, **kwargs)
        invocations = await invocation_records(runs, accepted.id)
        owner = next(
            item for item in invocations if item["id"] == projection.observer.invocation_id
        )
        if owner["kind"] == "subagent":
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Child output sealing failed.", 409)

    async def respond(payload):
        nonlocal parent_calls
        if "Complete this one admitted assignment" in json.dumps(payload["messages"][0]):
            return chat_stream()
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Inspect the interface",
                            "purpose": "analysis",
                            "task": "Return a short supported observation.",
                            "acceptance_criteria": ["Return an observation."],
                        },
                    )
                ]
            )
        await asyncio.Event().wait()

    monkeypatch.setattr(GraphEventProjection, "finalize", fail_child)
    transport(execution, respond)
    execution_task = asyncio.create_task(driver.execute(await runs.claim("child-finalization")))
    try:
        async with asyncio.timeout(8):
            while True:
                tasks = await repository.list()
                if tasks and tasks[0].status in {"failed", "succeeded"}:
                    break
                await asyncio.sleep(0.01)
        child = next(
            item
            for item in await invocation_records(runs, accepted.id)
            if item["kind"] == "subagent"
        )
        assert child["status"] == "failed"
        attempts = await ExecutionReads(runs.database).page(
            accepted.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
        )
        graph = next(
            item
            for item in attempts.items
            if item["invocation_id"] == child["id"] and item["kind"] == "graph"
        )
        assert graph["status"] == "failed"
        assert graph["error"]["message"] == "Child output sealing failed."
        assert tasks[0].status == "failed"
    finally:
        control = driver.controls.get(accepted.id)
        if control is not None:
            await asyncio.wait_for(control.stop("shutdown"), 3)
        execution_task.cancel()
        await asyncio.gather(execution_task, return_exceptions=True)


@pytest.mark.parametrize("cause", ["external_recovery", "scheduler_failure", "monitor_failure"])
async def test_recovery_stops_active_model_io_and_preserves_the_failure(
    execution, tmp_path, monkeypatch, cause
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    started = asyncio.Event()

    class OpenStream(httpx2.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            yield (chat_stream().split("\n\n")[0] + "\n\n").encode()
            started.set()
            await asyncio.Event().wait()

        async def aclose(self):
            self.closed = True

    response = OpenStream()
    original = ModulePipeline.reconcile

    async def fail_reconciliation(pipeline):
        if started.is_set() and cause == "scheduler_failure":
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Coordination snapshot is unavailable.", 409
            )
        await original(pipeline)

    def respond(request):
        payload = json.loads(request.content)
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return httpx2.Response(200, text=json_stream(decision("question")))
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=response)

    monkeypatch.setattr(ModulePipeline, "reconcile", fail_reconciliation)
    if cause == "monitor_failure":

        async def broken_control_read(identifier):
            assert identifier == accepted.id
            await started.wait()
            raise RuntimeError("private control transport details")

        monkeypatch.setattr(driver.control_poll, "wait", broken_control_read)
    driver.factory_builder = lambda authorize: ModelFactory(
        driver.credentials, authorize, transport=httpx2.MockTransport(respond)
    )
    execution_task = asyncio.create_task(driver.execute(await runs.claim("recovery-boundary")))
    try:
        await asyncio.wait_for(started.wait(), 5)
        if cause == "external_recovery":
            await runs.finish(
                accepted.id, accepted.generation, "recovery_required", "Saved recovery reason."
            )
        elif cause == "scheduler_failure":
            await driver.task_scheduler.notify(accepted.id)
        async with asyncio.timeout(6):
            while True:
                changed = runs.database.events_committed
                if (await runs.get(accepted.id)).status == "recovery_required":
                    break
                await changed.wait()
            await asyncio.shield(execution_task)
        assert response.closed
        current = await runs.get(accepted.id)
        reasons = {
            "external_recovery": "Saved recovery reason.",
            "scheduler_failure": (
                "Background task coordination could not advance. Progress is retained; "
                "inspect the failure details before continuing."
            ),
            "monitor_failure": (
                "Execution monitoring stopped. Review the saved run before resuming."
            ),
        }
        assert current.reason == reasons[cause]
        attempts = await ExecutionReads(runs.database).page(
            accepted.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
        )
        assert all(item["status"] != "running" for item in attempts.items)
        assert "private control transport details" not in json.dumps(attempts.items)
    finally:
        control = driver.controls.get(accepted.id)
        if control is not None:
            await asyncio.wait_for(control.stop("shutdown"), 3)
        execution_task.cancel()
        await asyncio.gather(execution_task, return_exceptions=True)


async def test_incomplete_graph_admission_leaves_no_active_invocation(execution, monkeypatch):
    runs, driver, session, requests, *_ = execution
    run = await accept(runs, session)

    async def cannot_open_attempt(*args, **kwargs):
        raise RuntimeError("private driver state")

    monkeypatch.setattr(driver.journal, "begin_attempt", cannot_open_attempt)
    await driver.execute(await runs.claim("interrupted-admission"))
    assert not requests
    assert (await runs.get(run.id)).status == "failed"
    assert await invocation_records(runs, run.id) == []


async def test_continuation_cannot_reopen_a_child_as_the_root(execution):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("owner")
    configuration = await runs.configuration(run.id)
    journal = driver.journal
    root = await journal.begin_invocation(run.id, run.generation, "parent")
    child = await journal.begin_invocation(
        run.id, run.generation, "child", kind="subagent", parent_id=root.id
    )
    await journal.finish_invocation(child.id, "waiting_input")
    with pytest.raises(ServiceError) as rejected:
        await journal.open_graph(run, configuration, {"invocation_id": child.id})
    assert rejected.value.details["recovery_required"] is True
    assert (await ExecutionReads(runs.database).invocation(child.id)).status == "waiting_input"


async def test_sealing_graph_rolls_back_if_a_model_attempt_is_still_active(execution):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("owner")
    journal = driver.journal
    graph = await journal.open_graph(run, await runs.configuration(run.id), None)
    model = await journal.begin_attempt(graph.invocation_id, "model", kind="model")
    with pytest.raises(ServiceError, match="active attempts"):
        await journal.seal_graph(
            run, graph, "succeeded", invocation_status="succeeded", diagnostic=None, resume=None
        )
    attempts = await ExecutionReads(runs.database).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    statuses = {item["id"]: item["status"] for item in attempts.items}
    assert statuses == {graph.attempt_id: "running", model.id: "running"}
    await journal.finish_attempt(model.id, "cancelled")
    await journal.seal_graph(
        run, graph, "cancelled", invocation_status="cancelled", diagnostic=None, resume=None
    )
    assert (
        await ExecutionReads(runs.database).invocation(graph.invocation_id)
    ).status == "cancelled"


async def test_resource_cleanup_preserves_the_primary_failure_and_requires_recovery(
    execution, monkeypatch
):
    from zeekagent.adapters.engines.langgraph import driver as driver_module

    runs, driver, session, requests, *_ = execution
    accepted = await accept(runs, session)
    open_models = driver_module.open_run_models

    @asynccontextmanager
    async def fail_cleanup(*args, **kwargs):
        async with open_models(*args, **kwargs) as models:
            try:
                yield models
            finally:
                raise RuntimeError("private model client shutdown details")

    def fail_preparation(*args, **kwargs):
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Missing execution binding.", 409)

    monkeypatch.setattr(driver_module, "open_run_models", fail_cleanup)
    monkeypatch.setattr(driver_module, "prepare_agent_execution", fail_preparation)
    await driver.execute(await runs.claim("resource-cleanup"))
    run = await runs.get(accepted.id)
    assert run.status == "recovery_required"
    assert run.reason == "Missing execution binding."
    assert not requests


async def test_cleanup_failure_keeps_the_checkpoint_and_closes_the_graph_attempt(
    execution, monkeypatch
):
    runs, driver, session, requests, *_ = execution
    accepted = await accept(runs, session)
    stop_run = driver.processes.stop_run

    async def interrupted_cleanup(identifier):
        await stop_run(identifier)
        raise RuntimeError("private process state")

    monkeypatch.setattr(driver.processes, "stop_run", interrupted_cleanup)
    await driver.execute(await runs.claim("cleanup-failure"))
    run = await runs.get(accepted.id)
    assert run.status == "recovery_required"
    assert run.checkpoint_sync == "confirmed" and run.checkpoint_ref is not None
    assert len(requests) == 1
    attempts = await ExecutionReads(runs.database).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    graph = next(item for item in attempts.items if item["kind"] == "graph")
    assert graph["status"] == "failed"
    assert graph["error"]["details"]["recovery_required"] is True
    assert "private process state" not in json.dumps(attempts.items)


async def test_recovery_during_tool_finalization_seals_the_attempt_without_repeating_the_write(
    execution, tmp_path, monkeypatch
):
    runs, driver, *_ = execution
    project = tmp_path / "project"
    session = await workspace_session(execution, project)
    run = await accept(runs, session)
    started, release = asyncio.Event(), asyncio.Event()
    tool_ids = set()
    original_begin, original_finish = driver.journal.begin_attempt, driver.journal.finish_attempt

    async def begin(*args, **kwargs):
        attempt = await original_begin(*args, **kwargs)
        if kwargs.get("kind") == "tool":
            tool_ids.add(attempt.id)
        return attempt

    async def finish(identifier, *args, **kwargs):
        if identifier in tool_ids:
            started.set()
            await release.wait()
        return await original_finish(identifier, *args, **kwargs)

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision())
        return tool_stream([("write_file", {"path": "written.txt", "content": "exactly once"})])

    monkeypatch.setattr(driver.journal, "begin_attempt", begin)
    monkeypatch.setattr(driver.journal, "finish_attempt", finish)
    transport(execution, respond)
    running = asyncio.create_task(driver.execute(await runs.claim("tool-finalization")))
    try:
        await asyncio.wait_for(started.wait(), 8)
        await runs.finish(run.id, run.generation, "recovery_required", "Saved recovery boundary.")
        stopping = asyncio.create_task(driver.controls[run.id].stop("shutdown"))
        await asyncio.sleep(0.1)
        release.set()
        await asyncio.wait_for(stopping, 5)
        await asyncio.wait_for(asyncio.shield(running), 5)
        attempts = await ExecutionReads(runs.database).page(
            run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
        )
        assert all(item["status"] != "running" for item in attempts.items)
        assert (project / "written.txt").read_text() == "exactly once"
        assert (await runs.get(run.id)).reason == "Saved recovery boundary."
    finally:
        release.set()
        control = driver.controls.get(run.id)
        if control is not None:
            await control.stop("shutdown")
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
