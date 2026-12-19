"""Exhausted external calls stop only their owning run and preserve recoverable work."""

import asyncio
import json

import httpx2
import pytest

from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_run_continuation import continuation
from tests.runtime.test_task_constraint_lifecycle import steer
from zeekagent.adapters.engines.langgraph.agent.api.run_continuations import RunContinuationService
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.execution.api.output_rates import OutputRateService
from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository
from zeekagent.domain.runs import RunCancel, TurnCreate


async def test_child_retry_exhaustion_drains_sibling_and_main_before_pausing(
    execution, tmp_path, monkeypatch
):
    async def no_wait(seconds):
        await asyncio.sleep(0)

    monkeypatch.setattr(
        "zeekagent.adapters.models.internal.integrations.model_retry_activity.wait_for_retry",
        no_wait,
        raising=False,
    )
    monkeypatch.setattr(
        "langchain.agents.middleware.model_retry.calculate_delay", lambda *args, **kwargs: 0
    )
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    sibling_started = asyncio.Event()
    sibling_settled = asyncio.Event()
    parent_settled = asyncio.Event()
    failures = 0
    parent_calls = 0
    resumed = False

    async def respond(payload):
        nonlocal failures, parent_calls
        if resumed:
            return tool_stream([("ask_user", {"prompt": "Which recovery approach should I use?"})])
        content = json.dumps(payload["messages"])
        if "Do not assume access to the parent conversation" in content:
            if "Exhaust the external service" in content:
                await sibling_started.wait()
                failures += 1
                raise httpx2.ConnectError("Private network diagnostics")
            sibling_started.set()
            try:
                await asyncio.Event().wait()
            finally:
                sibling_settled.set()
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": task,
                            "acceptance_criteria": ["Return supported findings"],
                            "title": task,
                            "purpose": "analysis",
                        },
                    )
                    for task in ("Exhaust the external service", "Inspect an independent module")
                ]
            )
        await sibling_started.wait()
        try:
            await asyncio.Event().wait()
        finally:
            parent_settled.set()

    transport(execution, respond)
    runner = asyncio.create_task(driver.execute(await runs.claim("external-failure")))
    try:
        await asyncio.wait_for(asyncio.shield(runner), 15)
        result = await runs.get(accepted.id)
        assert result.status == "paused", result.reason
        assert failures == 6
        assert "retries are exhausted" in result.reason
        assert "Private" not in result.reason
        assert sibling_settled.is_set() and parent_settled.is_set()
        assert result.checkpoint_ref is not None and result.checkpoint_sync == "confirmed"
        tasks = await AgentTaskRepository(runs.database, result.development_id).list()
        assert not any(task.status in {"queued", "running", "cancelling"} for task in tasks)
        assert (await OutputRateService(runs.database).get(result.id)).model_activity is None
        resumed = True
        await RunContinuationService(runs, driver.connections.saver).resume(
            result.id, continuation(result), result.version, "resume-child-exhaustion"
        )
        await driver.execute(await runs.claim("recover-child-exhaustion"))
        recovered = await runs.get(result.id)
        assert recovered.status == "waiting_input", recovered.reason
        assert failures == 6
    finally:
        if not runner.done():
            runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
        await driver.task_scheduler.close()


async def test_steering_interrupts_retry_backoff_without_waiting_for_its_deadline(
    execution, tmp_path, monkeypatch
):
    waiting = asyncio.Event()
    interrupted = asyncio.Event()

    async def wait(seconds):
        if not seconds:
            return
        waiting.set()
        try:
            await asyncio.Event().wait()
        finally:
            interrupted.set()

    monkeypatch.setattr(
        "zeekagent.adapters.models.internal.integrations.model_retry_activity.wait_for_retry",
        wait,
        raising=False,
    )
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)

    async def respond(payload):
        raise httpx2.ReadTimeout("Transient request failure")

    transport(execution, respond)
    runner = asyncio.create_task(driver.execute(await runs.claim("steer-backoff")))
    try:
        await asyncio.wait_for(waiting.wait(), 5)
        await steer(runs, accepted, "Reconsider the approach before continuing.", "steer-backoff")
        await asyncio.wait_for(interrupted.wait(), 2)
    finally:
        if not runner.done():
            runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
        await driver.task_scheduler.close()


@pytest.mark.parametrize("during_backoff", [False, True])
async def test_cancelling_initial_intent_does_not_wait_for_the_provider_or_retry_delay(
    execution, tmp_path, monkeypatch, during_backoff
):
    waiting = asyncio.Event()
    interrupted = asyncio.Event()
    prepared = asyncio.Event()
    release_preparation = asyncio.Event()
    original_prepare = FileToolMiddleware.prepare

    async def prepare(tools):
        await waiting.wait()
        prepared.set()
        await release_preparation.wait()
        await original_prepare(tools)

    monkeypatch.setattr(FileToolMiddleware, "prepare", prepare)

    async def wait(seconds):
        if not seconds:
            return
        waiting.set()
        try:
            await asyncio.Event().wait()
        finally:
            interrupted.set()

    monkeypatch.setattr(
        "zeekagent.adapters.models.internal.integrations.model_retry_activity.wait_for_retry",
        wait,
    )
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    original_files = {path.name: path.read_bytes() for path in (tmp_path / "project").iterdir()}

    async def respond(payload):
        if during_backoff:
            raise httpx2.ReadTimeout("Transient intent request failure")
        waiting.set()
        try:
            await asyncio.Event().wait()
        finally:
            interrupted.set()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Implement a new application."}]}
        ),
        "initial-intent-cancel",
    )
    runner = asyncio.create_task(driver.execute(await runs.claim("initial-intent-cancel")))
    try:
        await asyncio.wait_for(prepared.wait(), 5)
        current = await runs.get(accepted.body["run_id"])
        await runs.cancel(
            current.id,
            RunCancel(expected_version=current.version, expected_generation=current.generation),
            current.version,
            "cancel-initial-intent",
        )
        await asyncio.wait_for(interrupted.wait(), 2)
        release_preparation.set()
        await asyncio.wait_for(asyncio.shield(runner), 2)
        assert (await runs.get(current.id)).status == "cancelled"
        assert {
            path.name: path.read_bytes() for path in (tmp_path / "project").iterdir()
        } == original_files
    finally:
        release_preparation.set()
        if not runner.done():
            runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
        await driver.task_scheduler.close()
