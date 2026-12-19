"""Incomplete verification delivers a result and resumes without replaying completed effects."""

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_run_continuation import continuation
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from tests.runtime.test_workflow_delivery import reply, text_history, transport, workflow_view
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
    RunCollectionService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.storage.internal.application.history import HistoryService


@pytest.mark.parametrize("after_commit", [False, True])
async def test_incomplete_delivery_recovers_without_a_question_or_duplicate_effect(
    execution, tmp_path, monkeypatch, after_commit
):
    session = await configure(
        execution,
        tmp_path,
        max_repairs=0,
        checks=[
            {
                "name": "browser",
                "stage": "review",
                "instructions": "Inspect the guide in a browser.",
            }
        ],
    )
    original = execution[1].journal.phase
    crashed = False
    final_calls = 0
    initialized = False

    async def crash(run_id, generation, phase, **kwargs):
        nonlocal crashed
        result = None
        at_commit = phase.phase == "response" and phase.status == "completed"
        if not at_commit or after_commit or crashed:
            result = await original(run_id, generation, phase, **kwargs)
        if at_commit and not crashed:
            crashed = True
            raise RuntimeError("Interrupted final reply publication.")
        return result

    async def respond(payload):
        nonlocal initialized, final_calls
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if schema_name(payload) == "VerificationReport":
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(
                {
                    **report("blocked", dependencies=["guide.md"]),
                    "summary": "The configured browser runtime is unavailable.",
                    "findings": ["Real browser rendering remains unverified."],
                }
            )
        if not initialized:
            initialized = True
            return tool_stream([("write_file", {"path": "guide.md", "content": "Saved guide."})])
        if workflow_view(payload).get("stage") != "delivery":
            return reply("The guide is saved; no supported browser runtime is available.")
        final_calls += 1
        assert workflow_view(payload)["verification_status"] == "incomplete"
        assert not payload.get("tools")
        assert any(
            "briefly state the missing check and concrete reason" in str(message["content"])
            for message in payload["messages"]
        )
        return reply(
            "The guide is saved. Browser rendering remains unverified: no browser runtime."
        )

    monkeypatch.setattr(execution[1].journal, "phase", crash)
    transport(execution, respond)
    stopped = await start(execution, session)
    assert stopped.status == "failed", stopped.reason
    assert final_calls == 1
    runs, driver, *_ = execution
    questions = await RunCollectionService(runs.database).page(
        stopped.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    assert questions.items == []
    await RunContinuationService(runs, driver.connections.saver).resume(
        stopped.id, continuation(stopped), stopped.version, "resume-incomplete-result"
    )
    await driver.execute(await runs.claim("deliver-recorded-result"))
    completed = await runs.get(stopped.id)
    assert completed.status == "succeeded", completed.reason
    assert final_calls == 1
    delivery = next(p.details["delivery"] for p in completed.phases if p.phase == "response")
    assert delivery["verification_status"] == "incomplete"
    assert next(p for p in completed.phases if p.phase == "verify").status == "failed"
    tools = await HistoryService(runs.database).list_messages(
        session, role="tool", limit=100, cursor=None, snapshot_cursor=None
    )
    assert (
        sum(
            block.get("tool_name") == "write_file"
            for item in tools.items
            for block in item["content_blocks"]
        )
        == 1
    )
    assert (tmp_path / "project" / "guide.md").read_text() == "Saved guide."
    assert (await text_history(execution, session)).count(
        "The guide is saved. Browser rendering remains unverified: no browser runtime."
    ) == 1
