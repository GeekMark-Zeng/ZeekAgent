"""Startup preparation overlaps pure analysis without moving scope admission outside the graph."""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_run_continuation import continuation
from tests.runtime.test_task_constraint_lifecycle import steer
from tests.runtime.test_task_constraints import is_scope_request, scope_decision
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.planning.intent import IntentStage
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.storage.api.contexts import ContextService
from zeekagent.adapters.storage.api.execution_tables import attempts
from zeekagent.adapters.storage.api.task_constraints import read_scope, scope_id
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import TurnCreate


async def test_native_workspace_snapshot_can_finish_while_the_primary_model_is_opening(
    execution, tmp_path, monkeypatch
):
    from zeekagent.adapters.engines.langgraph import driver as driver_module

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    snapshot_ready = asyncio.Event()
    actual_open = driver_module.open_run_models
    capture = FileToolMiddleware.capture_boundary

    @asynccontextmanager
    async def open_after_snapshot(*args, **kwargs):
        async with actual_open(*args, **kwargs) as models:
            await asyncio.wait_for(snapshot_ready.wait(), 2)
            yield models

    async def capture_snapshot(tools, **kwargs):
        observed = await capture(tools, **kwargs)
        if kwargs.get("fresh"):
            snapshot_ready.set()
        return observed

    async def reply(body):
        if is_scope_request(body):
            return json_stream(scope_decision("keep"))
        if "Classify the user's current goal" in json.dumps(body):
            return json_stream(decision("question"))
        return chat_stream()

    monkeypatch.setattr(driver_module, "open_run_models", open_after_snapshot)
    monkeypatch.setattr(FileToolMiddleware, "capture_boundary", capture_snapshot)
    transport(execution, reply)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "What is here?"}]}),
        "startup",
    )
    await driver.execute(await runs.claim("worker"))
    final = await runs.get(accepted.body["run_id"])
    assert final.status == "succeeded" and snapshot_ready.is_set(), final.reason


async def test_model_open_failure_joins_inflight_workspace_capture(
    execution, tmp_path, monkeypatch
):
    from zeekagent.adapters.engines.langgraph import driver as driver_module

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    started, released = asyncio.Event(), asyncio.Event()

    async def pending_capture(*args, **kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            released.set()

    async def fail_open(*args):
        await asyncio.wait_for(started.wait(), 2)
        raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Model client unavailable.", 503)

    context = AsyncMock()
    context.__aenter__.side_effect = fail_open
    monkeypatch.setattr(driver_module, "open_run_models", lambda *args, **kwargs: context)
    monkeypatch.setattr(FileToolMiddleware, "capture_boundary", pending_capture)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Inspect the notes."}]}),
        "cancel",
    )
    await driver.execute(await runs.claim("worker"))
    final = await runs.get(accepted.body["run_id"])
    assert final.status == "failed" and "Model client unavailable" in final.reason
    assert released.is_set()


@pytest.mark.parametrize("intent_mode", ["auto", "off"])
async def test_first_turn_intent_overlaps_preparation_but_scope_is_admitted_before_tools(
    execution, tmp_path, monkeypatch, intent_mode
):
    runs, driver, _, requests, config_path, config = execution
    config["settings"].setdefault("pipeline", {})["intent"] = intent_mode
    config_path.write_text(json.dumps(config), encoding="utf-8")
    session = await workspace_session(execution, tmp_path / "project")
    analysis_started = asyncio.Event()
    prepared = asyncio.Event()
    original = FileToolMiddleware.prepare
    observed = []

    async def prepare(tools):
        await asyncio.wait_for(analysis_started.wait(), timeout=2)
        async with runs.database.engine.connect() as connection:
            pending = await read_scope(connection, scope_id(tools.run))
        observed.append(pending.pending)
        await original(tools)
        prepared.set()

    monkeypatch.setattr(FileToolMiddleware, "prepare", prepare)

    async def respond(payload):
        if len(requests) == 1:
            analysis_started.set()
            return json_stream(decision())
        assert prepared.is_set()
        if len(requests) == 2:
            return tool_stream([("write_file", {"path": "result.txt", "content": "Ready"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Implement this game."}]}),
        "overlapping-startup",
    )
    await driver.execute(await runs.claim("worker"))
    final = await runs.get(accepted.body["run_id"])
    assert final.status == "succeeded", final.reason
    assert observed == [True]
    copy, *_ = await services(execution, session)
    assert (Path(copy.root_path) / "result.txt").read_text() == "Ready"
    assert len(requests) == 3
    timing = next(phase for phase in final.phases if phase.phase == "execute").details["startup"]
    names = {step["name"] for step in timing["steps"]}
    assert {"intent_preparation", "workspace_snapshot", "context_assembly"} <= names
    assert timing["overlap_ms"] > 0
    history = await ContextService(runs.database).history(session)
    diagnostics = [
        item
        for context in history.items
        for item in context.diagnostics
        if item.code == "startup_preparation"
    ]
    assert len(diagnostics) == 1
    assert diagnostics[0].details["steps"][-1]["name"] == "first_model_input"
    assert diagnostics[0].details["wall_ms"] >= timing["wall_ms"]


@pytest.mark.skipif(sys.platform != "win32", reason="Native snapshot browsers require Windows")
async def test_interrupted_workspace_preparation_joins_its_service_owned_browser_probe(
    execution, tmp_path, monkeypatch
):
    from zeekagent.adapters.browser.api import browser_sdk_capability
    from zeekagent.adapters.engines.langgraph.agent.internal.planning import execution_preflight

    runs, driver, _, _, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    started, released = asyncio.Event(), asyncio.Event()

    async def probe(*args, **kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            released.set()

    async def fail_before_graph(*args, **kwargs):
        await asyncio.wait_for(started.wait(), 2)
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Workspace preparation interrupted.", 403)

    monkeypatch.setattr(execution_preflight, "probe_workspace_isolation", AsyncMock())
    monkeypatch.setattr(browser_sdk_capability, "probe_browser_sdk", probe)
    monkeypatch.setattr(FileToolMiddleware, "capture_boundary", fail_before_graph)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Inspect the report."}]}),
        "cancel-observation",
    )
    await driver.execute(await runs.claim("worker"))
    final = await runs.get(accepted.body["run_id"])
    assert final.status == "failed" and started.is_set() and released.is_set()


async def test_failed_local_preparation_cancels_inflight_analysis(execution, tmp_path, monkeypatch):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    analysis_started, analysis_cancelled = asyncio.Event(), asyncio.Event()

    async def respond(payload):
        analysis_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            analysis_cancelled.set()

    async def fail(tools):
        await asyncio.wait_for(analysis_started.wait(), timeout=2)
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Workspace access was revoked.", 403)

    transport(execution, respond)
    monkeypatch.setattr(FileToolMiddleware, "prepare", fail)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Implement this game."}]}),
        "cancel-preparation",
    )
    await driver.execute(await runs.claim("worker"))
    final = await runs.get(accepted.body["run_id"])
    assert final.status == "failed" and "revoked" in final.reason
    assert analysis_cancelled.is_set() and len(requests) == 1
    async with runs.database.engine.connect() as connection:
        records = (
            (await connection.execute(select(attempts).where(attempts.c.run_id == final.id)))
            .mappings()
            .all()
        )
    assert not any(item["status"] == "running" for item in records)
    graph = next(item for item in records if item["kind"] == "graph")
    steps = graph["snapshot_json"]["error"]["details"]["startup"]["steps"]
    assert {step["name"]: step["status"] for step in steps} == {
        "primary_model_open": "completed",
        "file_capabilities": "failed",
        "intent_preparation": "cancelled",
    }


async def test_new_user_guidance_invalidates_unadmitted_preparation(
    execution, tmp_path, monkeypatch
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    analysis_started, finish_analysis = asyncio.Event(), asyncio.Event()
    original = FileToolMiddleware.prepare
    changed = False
    scope_calls = 0

    async def prepare(tools):
        nonlocal changed
        if not changed:
            changed = True
            await asyncio.wait_for(analysis_started.wait(), timeout=2)
            await steer(runs, tools.run, "Do not modify files.", "readonly-guidance")
            finish_analysis.set()
        await original(tools)

    async def respond(payload):
        nonlocal scope_calls
        if is_scope_request(payload):
            scope_calls += 1
            if scope_calls == 1:
                analysis_started.set()
                await finish_analysis.wait()
                return json_stream(decision())
            from tests.runtime.test_intent_pipeline import with_steering

            return json_stream(
                with_steering(payload, scope_decision(evidence="Do not modify files."))
            )
        return chat_stream()

    transport(execution, respond)
    monkeypatch.setattr(FileToolMiddleware, "prepare", prepare)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Implement this game."}]}),
        "changed-preparation",
    )
    await driver.execute(await runs.claim("worker"))
    final = await runs.get(accepted.body["run_id"])
    assert final.status == "succeeded", final.reason
    async with runs.database.engine.connect() as connection:
        scope = await read_scope(connection, scope_id(final))
    assert not scope.pending and len(scope.restrictions) == 1
    assert not scope.permits("result.txt", "create")
    assert scope_calls == 2


async def test_checkpoint_resume_reuses_completed_unadmitted_assessment(
    execution, tmp_path, monkeypatch
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    original = IntentStage.analyze
    record = IntentStage.record_phase
    prepared = asyncio.Event()
    fail = True

    async def record_phase(stage, phase):
        await record(stage, phase)
        if phase.phase == "intent" and phase.status == "completed":
            prepared.set()

    async def analyze(stage, state):
        nonlocal fail
        if fail:
            fail = False
            await asyncio.wait_for(prepared.wait(), timeout=2)
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "Local preparation interrupted.", 503
            )
        return await original(stage, state)

    async def respond(payload):
        return json_stream(decision("question")) if is_scope_request(payload) else chat_stream()

    transport(execution, respond)
    monkeypatch.setattr(IntentStage, "analyze", analyze)
    monkeypatch.setattr(IntentStage, "record_phase", record_phase)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Explain this project."}]}),
        "resume-preparation",
    )
    await driver.execute(await runs.claim("worker"))
    failed = await runs.get(accepted.body["run_id"])
    assert failed.status == "failed" and failed.checkpoint_ref is not None
    assert len(requests) == 1

    await RunContinuationService(runs, driver.connections.saver).resume(
        failed.id, continuation(failed), failed.version, "resume-with-receipt"
    )
    await driver.execute(await runs.claim("resumed-worker"))
    final = await runs.get(failed.id)
    assert final.status == "succeeded", final.reason
    assert len(requests) == 2
    assert sum(is_scope_request(payload) for payload in requests) == 1
    assert any(phase.details.get("source") == "saved_preparation" for phase in final.phases)
