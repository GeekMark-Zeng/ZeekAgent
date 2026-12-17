"""Nested workflow Agent models keep independent inputs and honor in-flight guidance."""

import pytest

from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_workflow_tool import workflow_tool_api as workflow_tool_api
from tests.api.test_workflow_conversion import document as document
from tests.persistence.test_workflow_versions import approval_document as approval_document


@pytest.fixture
async def agent_workflow(workflow_tool_api):
    _, client, session, selected, requests = workflow_tool_api
    inputs = {"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]}
    outputs = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
    flow = {
        "schema_version": "zeek.workflow/1",
        "id": "tool-agent",
        "version": "1",
        "input_schema": inputs,
        "output_schema": outputs,
        "state_schema": {"type": "object", "additionalProperties": False},
        "nodes": {
            "generate": {
                "type": "agent",
                "agent_ref": "builtin:zeekagent",
                "model_ref": None,
                "input_schema": inputs,
                "output_schema": outputs,
                "tools": [],
                "bindings": {"topic": {"from": "/input/topic"}},
                "prompt": "Return the result.",
            }
        },
        "entry": "generate",
        "edges": [{"from": "generate", "to": "END"}],
        "output_bindings": {"text": {"from": "/nodes/generate/output/text"}},
    }
    created = await client.post(
        "/api/v1/workflows",
        headers={"Idempotency-Key": "agent-workflow"},
        json={
            "name": "Agent workflow",
            "write_scope": {"scope": "user"},
            "document": flow,
            "enabled": True,
        },
    )
    assert created.status_code == 201, created.text
    selected.update(created.json())
    return workflow_tool_api


async def test_sim_cannot_start_an_agent_through_a_frozen_workflow(agent_workflow):
    _, client, session, selected, requests = agent_workflow
    accepted = (
        await create_turn(
            client, session["id"], "sim-agent", "Use run_workflow", harness_mode="sim"
        )
    ).json()
    run = await wait_status(client, accepted["run_id"], {"succeeded", "failed", "waiting_input"})
    assert run["status"] == "succeeded"
    assert not any(item.get("response_format") for item in requests)
    tools = [item["function"] for item in requests[0]["tools"]]
    workflow = next(item for item in tools if item["name"] == "run_workflow")
    assert selected["id"] not in workflow["description"]
    assert "ACTUAL AGENT OUTPUT" not in str(requests[-1]["messages"])
    assert "Standard" in str(requests[-1]["messages"])


@pytest.mark.parametrize("guided", [False, True])
async def test_workflow_tool_agent_receives_only_its_input_and_applied_guidance(
    agent_workflow, guided
):
    _, client, session, selected, requests = agent_workflow

    async def guide():
        current_session = (await client.get(f"/api/v1/sessions/{session['id']}")).json()
        run = (await client.get(f"/api/v1/runs/{current_session['active_run_id']}")).json()
        response = await client.post(
            f"/api/v1/runs/{run['id']}/inputs",
            headers={"Idempotency-Key": "node-guide", "If-Match": f'"{run["version"]}"'},
            json={
                "kind": "steer",
                "expected_generation": run["generation"],
                "input": {"content_blocks": [{"type": "text", "text": "NODE GUIDANCE"}]},
            },
        )
        assert response.status_code == 202, response.text

    if guided:
        selected["node_callback"] = guide
    accepted = (
        await create_turn(client, session["id"], "node-agent", "PRIVATE MAIN CONTEXT")
    ).json()
    run = await wait_status(
        client,
        accepted["run_id"],
        {"succeeded", "failed", "waiting_input", "recovery_required"},
        # Guidance restarts the nested model at a durable boundary, adding checkpoint I/O.
        # This test checks context isolation and output replacement, not an eight-second SLA.
        timeout_seconds=30,
    )
    assert run["status"] == "succeeded", run
    assert run["generation"] == 1
    nodes = [item for item in requests if item.get("response_format")]
    assert len(nodes) == (2 if guided else 1)
    assert all("PRIVATE MAIN CONTEXT" not in str(item["messages"]) for item in nodes)
    assert all("WORKFLOW INPUT 0" in str(item["messages"]) for item in nodes)
    assert "ACTUAL AGENT OUTPUT" in str(requests[-1]["messages"])
    assert "OBSOLETE NODE OUTPUT" not in str(requests[-1]["messages"])
    if guided:
        assert "NODE GUIDANCE" in str(nodes[-1]["messages"])
        assert "NODE GUIDANCE" in str(requests[-1]["messages"])
