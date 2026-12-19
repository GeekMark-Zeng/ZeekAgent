"""A native execution-step fuse pauses a real run and resumes only unfinished work."""

import asyncio
import json

from tests.runtime.task_responses import settle_tasks
from tests.runtime.test_delegation import invocation_records, transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_run_continuation import continuation
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog, EventScope


async def test_step_fuse_pauses_with_a_reason_and_resume_does_not_repeat_a_write(
    execution, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.execution.internal.runtime.graph_budgets.AGENT_STEP_LIMIT",
        16,
    )
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    calls = 0
    finishing = False

    async def respond(payload):
        nonlocal calls
        calls += 1
        if finishing:
            return await settle_tasks(execution, payload)
        if calls == 1:
            return tool_stream([("write_file", {"path": "saved.txt", "content": "saved once"})])
        return tool_stream([("read_file", {"path": "saved.txt"})])

    transport(execution, respond)
    initial = await accept(runs, session)
    await driver.execute(await runs.claim("before-budget"))
    paused = await runs.get(initial.id)
    assert paused.status == "paused"
    assert paused.checkpoint_sync == "confirmed"
    assert (root / "saved.txt").read_text() == "saved once"
    assert len(await effect_rows(runs, initial.id)) == 1
    attempts = await ExecutionReads(runs.database).page(
        initial.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    graph_attempt = next(item for item in attempts.items if item["kind"] == "graph")
    assert graph_attempt["error"]["code"] == "graph_step_budget_exhausted"
    assert graph_attempt["error"]["details"]["step_limit"] == 16
    assert graph_attempt["error"]["details"]["scope"] == "agent"
    assert any(
        phase.details.get("diagnostic", {}).get("code") == "graph_step_budget_exhausted"
        for phase in paused.phases
    )
    assert (await invocation_records(runs, initial.id))[0]["status"] == "paused"
    log = EventLog(runs.database)
    scope = EventScope(run_id=initial.id)
    cursor = await log.start(scope, cursor=None, initial="replay")
    events = (await log.read(scope, cursor)).events
    assert any("step safety budget" in str(event.payload) for event in events)
    assert not any(event.type == "run.finished" for event in events)

    calls_at_pause = calls
    finishing = True
    await RunContinuationService(runs, driver.connections.saver).resume(
        initial.id, continuation(paused), paused.version, "resume-budget-checkpoint"
    )
    await driver.execute(await runs.claim("after-budget"))
    final = await runs.get(initial.id)
    assert final.status == "succeeded"
    assert (final.id, final.thread_id, final.generation, final.development_id) == (
        initial.id,
        initial.thread_id,
        initial.generation,
        initial.development_id,
    )
    assert calls == calls_at_pause + 1
    assert len(await effect_rows(runs, initial.id)) == 1
    assert (root / "saved.txt").read_text() == "saved once"
    assert len(await invocation_records(runs, initial.id)) == 1


async def test_specialist_step_exhaustion_returns_saved_error_to_the_parent(execution, monkeypatch):
    import zeekagent.adapters.engines.langgraph.execution.internal.runtime.graph_budgets as budgets

    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_invocation.agent_config",
        lambda config=None: {**budgets.agent_config(config), "recursion_limit": 16},
    )
    runs, driver, session, *_ = execution
    received = []
    child_calls = 0

    async def respond(payload):
        nonlocal child_calls
        if "Do not assume access to the parent conversation" in json.dumps(payload["messages"]):
            child_calls += 1
            return tool_stream([("read_artifact", {"artifact_id": f"missing-{child_calls}"})])
        results = [message for message in payload["messages"] if message["role"] == "tool"]
        if results:
            current = json.loads(results[-1]["content"])
            received.extend(
                task["result"]
                for task in current.get("tasks", [])
                if task["status"] == "failed" and task.get("result", {}).get("error")
            )
            return await settle_tasks(execution, payload)
        return tool_stream(
            [
                (
                    "start_agent_task",
                    {
                        "task": "Inspect evidence",
                        "title": "researcher",
                        "purpose": "analysis",
                        "acceptance_criteria": ["Return the bounded assigned result."],
                    },
                )
            ]
        )

    transport(execution, respond)
    initial = await accept(runs, session)
    await asyncio.wait_for(driver.execute(await runs.claim("child-step-fuse")), 30)
    assert (await runs.get(initial.id)).status == "succeeded"
    assert 1 < child_calls < 12
    assert len(received) == 1
    assert received[0]["status"] == "failed"
    assert received[0]["error"]["code"] == "graph_step_budget_exhausted"
    assert received[0]["error"]["details"]["step_limit"] == 16
    assert received[0]["invocation_id"] and received[0]["messages_url"]
