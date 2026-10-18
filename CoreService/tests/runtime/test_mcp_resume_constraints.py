"""Scope clarification cannot steal an MCP answer or repeat a confirmed protocol round."""

import json

import pytest

from tests.api.test_approvals import decide
from tests.api.test_mcp_connections import connections_api as connections_api
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_tool_resume_constraints import answer, new_pending_question
from tests.runtime.test_mcp_tools import ModelTransport
from tests.runtime.test_mcp_tools import mcp_agent as mcp_agent
from tests.runtime.test_task_constraints import scope_decision


@pytest.mark.parametrize(
    "connections_api", [{"model_transport": ModelTransport(), "elicitation": True}], indirect=True
)
async def test_scope_clarification_preserves_mcp_answer_and_confirmed_round(mcp_agent):
    fixture, _ = mcp_agent
    app, client, _, session, _, _ = fixture
    accepted = (await create_turn(client, session["id"], "scope-mcp-run")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed"})
    assert run["status"] == "waiting_approval", run
    approval = await app.state.approvals.get(run["pending_approval_ids"][0])
    assert (await decide(client, approval)).status_code == 200
    run = await wait_status(client, run["id"], {"waiting_input", "failed", "recovery_required"})
    assert run["status"] == "waiting_input", run
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    original = next(item for item in questions if item["status"] == "pending")
    assert app.state.mcp_test_calls == ["prompt"]
    analyses = 0

    async def resolve(_):
        nonlocal analyses
        analyses += 1
        return (
            scope_decision("clarify", question="Which exact files may change?")
            if analyses == 1
            else scope_decision("release", evidence="Withdraw the ambiguous restriction.")
        )

    app.state.mcp_test_transport.scope_reply = resolve
    await answer(
        client,
        run["id"],
        original["id"],
        json.dumps({"responses": {"label": {"action": "accept", "content": {"value": "amber"}}}}),
        "original-answer",
    )
    clarification, questions = await new_pending_question(client, run["id"], original["id"])
    assert clarification["prompt"] == "Which exact files may change?"
    assert next(item for item in questions if item["id"] == original["id"])["status"] == "answered"
    assert app.state.mcp_test_calls == ["prompt"]
    await answer(
        client,
        run["id"],
        clarification["id"],
        "Withdraw the ambiguous restriction.",
        "scope-answer",
    )
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert final["generation"] == run["generation"] and analyses == 2
    assert app.state.mcp_test_calls == ["prompt", "complete"]
    operation = await app.state.operations.get(approval.operation_id)
    assert operation.status == "succeeded"
    _, data = await app.state.artifacts.content(operation.result["artifact_id"])
    assert "amber" in data.decode() and "Withdraw" not in data.decode()
