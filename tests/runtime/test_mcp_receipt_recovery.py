"""Reconciled native MCP receipts must be usable before an unknown effect becomes final."""

import json

import pytest
from langchain_core.messages import ToolMessage
from mcp.types import (
    CallToolResult,
    ElicitRequest,
    ElicitRequestFormParams,
    InputRequiredResult,
    TextContent,
)
from sqlalchemy import select

from tests.api.test_approvals import decide
from tests.api.test_artifacts import upload
from tests.api.test_mcp_connections import connections_api as connections_api
from tests.api.test_operation_receipts import resolve_receipt
from tests.api.test_run_execution import create_turn, wait_status
from tests.runtime.test_mcp_tools import ModelTransport
from tests.runtime.test_mcp_tools import mcp_agent as mcp_agent
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins


@pytest.fixture
async def unknown_mcp(mcp_agent, monkeypatch, request):
    import zeekagent.adapters.engines.langgraph.agent.internal.tools.mcp_tools as tools
    import zeekagent.adapters.engines.langgraph.execution.internal.runtime.mcp_rounds as rounds

    fixture, tool = mcp_agent
    app, client, _, session, sent, _ = fixture
    target = rounds if request.node.callspec.params["fault"] == "round" else tools
    publish = target.publish_tool_artifact

    async def fail_receipt(*args, **kwargs):
        raise OSError("The response arrived but its artifact was not saved.")

    monkeypatch.setattr(target, "publish_tool_artifact", fail_receipt)
    accepted = (await create_turn(client, session["id"], "unknown-mcp")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed"})
    assert run["status"] == "waiting_approval", run
    review = await app.state.approvals.get(run["pending_approval_ids"][0])
    assert (await decide(client, review)).status_code == 200
    stopped = await wait_status(client, run["id"], {"recovery_required", "failed", "succeeded"})
    assert stopped["status"] == "recovery_required", stopped
    operations = (await client.get(f"/api/v1/runs/{run['id']}/operations")).json()["items"]
    unknown = [item for item in operations if item["status"] == "unknown"]
    assert len(unknown) == 1
    monkeypatch.setattr(target, "publish_tool_artifact", publish)
    return app, client, stopped, unknown[0], tool, sent


def received_data(operation, tool):
    if operation["normalized_action"]["kind"] == "mcp_round":
        return (
            CallToolResult(content=[TextContent(type="text", text="Recovered reply")])
            .model_dump_json()
            .encode()
        )
    return (
        ToolMessage(name=tool["id"], tool_call_id="call_0", content="Recovered reply")
        .model_dump_json()
        .encode()
    )


async def resume_run(client, run, expected, key="resume"):
    current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    resumed = await client.post(
        f"/api/v1/runs/{run['id']}/resume",
        headers={"If-Match": f'"{current["version"]}"', "Idempotency-Key": key},
        json={
            "expected_version": current["version"],
            "expected_generation": current["generation"],
            "action": "continue",
            "checkpoint_ref": current["checkpoint_ref"],
        },
    )
    assert resumed.status_code == 202, resumed.text
    # The previous attempt may still be finalizing after admission. Await the requested state.
    try:
        finished = await wait_status(client, run["id"], {expected, "failed"}, timeout_seconds=12)
    except TimeoutError:
        snapshot = (await client.get(f"/api/v1/runs/{run['id']}/snapshot")).json()
        pytest.fail(json.dumps(snapshot, indent=2))
    assert finished["status"] == expected, json.dumps(finished, indent=2)
    return finished


@pytest.mark.parametrize("connections_api", [{"model_transport": ModelTransport()}], indirect=True)
@pytest.mark.parametrize("fault", ["round", "final"])
@pytest.mark.parametrize("invalid", ["json", "identity"])
async def test_invalid_mcp_receipt_can_be_corrected_and_resumed_without_remote_reexecution(
    unknown_mcp, fault, invalid
):
    app, client, run, operation, tool, sent = unknown_mcp
    good = received_data(operation, tool)
    bad = (
        b"not-json"
        if invalid == "json"
        else (
            b'{"inputRequests": {}}'
            if fault == "round"
            else ToolMessage(name="another_tool", tool_call_id="call_0", content="Wrong owner")
            .model_dump_json()
            .encode()
        )
    )
    uploaded = await upload(
        client, data=bad, media="application/json", purpose="evidence", key="bad"
    )
    assert uploaded.status_code == 201, uploaded.text
    artifact = uploaded.json()
    receipt = {
        "artifact_id": artifact["id"],
        **({"input_required": False} if fault == "round" else {}),
    }
    rejected = await resolve_receipt(client, operation, artifact, receipt)
    assert rejected.status_code == 422, rejected.text
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation
    corrected_artifact = (
        await upload(client, data=good, media="application/json", purpose="evidence", key="good")
    ).json()
    receipt["artifact_id"] = corrected_artifact["id"]
    # The result reference is deliberately different from the evidence attachment.
    accepted = await resolve_receipt(client, operation, artifact, receipt)
    assert accepted.status_code == 200, accepted.text
    assert (await resolve_receipt(client, operation, artifact, receipt)).json() == accepted.json()
    await resume_run(client, run, "succeeded")
    calls = [json.loads(item.content) for item in sent if item.method == "POST"]
    assert sum(item.get("method") == "tools/call" for item in calls) == 1
    async with app.state.connections.business.engine.connect() as connection:
        pin = await connection.scalar(
            select(retention_pins.c.target_id).where(
                retention_pins.c.target_kind == "artifact",
                retention_pins.c.target_id == corrected_artifact["id"],
                retention_pins.c.owner_kind == "operation_resolution",
            )
        )
    assert pin == corrected_artifact["id"]


@pytest.mark.parametrize(
    "connections_api", [{"model_transport": ModelTransport(), "elicitation": True}], indirect=True
)
@pytest.mark.parametrize("fault", ["round"])
@pytest.mark.parametrize("wire_names", [False, True])
@pytest.mark.parametrize("recover_answer", [False, True])
async def test_reconciled_elicitation_restores_question_and_sends_only_answer_round(
    unknown_mcp, fault, wire_names, recover_answer, monkeypatch
):
    app, client, run, operation, _, sent = unknown_mcp
    required = InputRequiredResult(
        inputRequests={
            "label": ElicitRequest(
                params=ElicitRequestFormParams(
                    message="Choose the label.",
                    requestedSchema={
                        "type": "object",
                        "properties": {"value": {"type": "string", "minLength": 1}},
                        "required": ["value"],
                    },
                )
            )
        }
    )
    artifact = (
        await upload(
            client,
            data=required.model_dump_json(by_alias=wire_names).encode(),
            media="application/json",
            purpose="evidence",
            key="recovered-question",
        )
    ).json()
    resolved = await resolve_receipt(
        client, operation, artifact, {"artifact_id": artifact["id"], "input_required": True}
    )
    assert resolved.status_code == 200, resolved.text
    waiting = await resume_run(client, run, "waiting_input")
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert len(questions) == 1 and questions[0]["status"] == "pending"
    assert app.state.mcp_test_calls == ["prompt"]
    if recover_answer:

        async def hold_dispatch(*args, **kwargs):
            return False

        monkeypatch.setattr(RunContinuationService, "queue_answered", hold_dispatch)
    answered = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"If-Match": f'"{waiting["version"]}"', "Idempotency-Key": "answer"},
        json={
            "kind": "answer",
            "expected_generation": waiting["generation"],
            "question_id": questions[0]["id"],
            "input": {
                "content_blocks": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "responses": {
                                    "label": {"action": "accept", "content": {"value": "amber"}}
                                }
                            }
                        ),
                    }
                ]
            },
        },
    )
    assert answered.status_code == 202, answered.text
    if recover_answer:
        await app.state.runs.finish(
            run["id"],
            waiting["generation"],
            "recovery_required",
            "The service stopped after saving the new answer, before dispatch.",
        )
        finished = await resume_run(client, run, "succeeded", key="answer-resume")
    else:
        finished = await wait_status(
            client, run["id"], {"succeeded", "failed", "recovery_required"}
        )
    assert finished["status"] == "succeeded", json.dumps(finished, indent=2)
    assert app.state.mcp_test_calls == ["prompt", "complete"]
    calls = [json.loads(item.content) for item in sent if item.method == "POST"]
    assert sum(item.get("method") == "tools/call" for item in calls) == 2
