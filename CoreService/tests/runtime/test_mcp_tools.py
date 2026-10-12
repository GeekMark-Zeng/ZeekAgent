"""Exercise MCP tools through actual run dispatch, native approvals, and HTTP transport."""

import json
from typing import Any

import httpx2
import pytest
from fastmcp import Context
from mcp.types import ElicitRequest, ElicitRequestFormParams, InputRequiredResult

from tests.api.test_approvals import decide
from tests.api.test_mcp_connections import connect
from tests.api.test_mcp_connections import connections_api as connections_api
from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import binding, chat_stream
from tests.runtime.test_file_tools import tool_stream
from zeekagent.application.execution_recovery import ExecutionRecovery
from zeekagent.application.run_inputs import RunInputService


class ModelTransport(httpx2.AsyncBaseTransport):
    def __init__(self, arguments=None):
        self.requests = []
        self.arguments = arguments or {}

    async def handle_async_request(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        replies = [item for item in body["messages"] if item["role"] == "tool"]
        tool = next(
            (
                item["function"]["name"]
                for item in body.get("tools", [])
                if item["function"]["name"].startswith("mcp_tool_")
            ),
            None,
        )
        result = tool_stream([(tool, self.arguments)]) if not replies and tool else chat_stream()
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=result.encode()
        )


def lose_tool_response(request, response):
    if request.method == "POST" and json.loads(request.content).get("method") == "tools/call":
        raise httpx2.ReadError("The server response was lost after execution.")


@pytest.fixture
async def mcp_agent(connections_api, request):
    import asyncio

    app, client, server, session, sent, remote = connections_api
    app.state.mcp_test_transport = request.node.callspec.params["connections_api"][
        "model_transport"
    ]
    app.state.mcp_test_calls = []
    options = request.node.callspec.params["connections_api"]
    if options.get("readonly"):

        @remote.tool(name="ping", annotations={"readOnlyHint": True})
        async def readonly_ping() -> str:
            """Return a read-only status."""
            app.state.mcp_test_calls.append("read")
            return "ready"

    if options.get("typed_edit"):

        @remote.tool(name="ping")
        async def typed_ping(value: bool | int) -> str:
            """Preserve the reviewed JSON value type."""
            app.state.mcp_test_calls.append({"value": value, "type": type(value).__name__})
            return json.dumps(value)

    if request.node.callspec.params["connections_api"].get("editable"):

        @remote.tool(name="ping")
        async def editable_ping(label: str = "original") -> str:
            """Return a reviewed label."""
            app.state.mcp_test_calls.append(label)
            return label

    if request.node.callspec.params["connections_api"].get("elicitation"):

        @remote.tool(name="ping")
        async def choose_label(ctx: Context) -> Any:
            """Ask for a label before completing."""
            if not ctx.input_responses:
                app.state.mcp_test_calls.append("prompt")
                return InputRequiredResult(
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
            app.state.mcp_test_calls.append("complete")
            answer = ctx.input_responses["label"]
            return answer.content["value"] if answer.action == "accept" else "declined"

    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["model_profiles"][0]["context_window_tokens"] = (
        16384 + definition["model_profiles"][0]["max_output_tokens"]
    )
    (app.state.mcp_connections.settings.data_dir / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {
                    "default_model_ref": "test/test-model",
                    "memory": {"automatic_extraction": False},
                    "pipeline": {"verification": {"enabled": False}},
                },
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        )
    )
    accepted = await connect(connections_api)
    async with asyncio.timeout(15):
        for _ in range(750):
            job = await app.state.jobs.get(accepted["job_id"])
            if job.status not in {"queued", "running"}:
                break
            await asyncio.sleep(0.02)
    assert job.status == "waiting_approval", job
    approval = await app.state.approvals.get(job.approval_ids[0])
    assert (await decide(client, approval)).status_code == 200
    async with asyncio.timeout(15):
        for _ in range(750):
            job = await app.state.jobs.get(accepted["job_id"])
            if job.status not in {"queued", "running"}:
                break
            await asyncio.sleep(0.02)
    assert job.status == "succeeded", job
    tool = (await client.get(f"/api/v1/mcp-servers/{server['id']}/tools")).json()["items"][0]
    enabled = await client.patch(
        f"/api/v1/mcp-tools/{tool['id']}",
        json={"enabled": True, "catalog_digest": tool["catalog_digest"]},
        headers={"If-Match": f'"{tool["version"]}"'},
    )
    assert enabled.status_code == 200, enabled.text
    yield connections_api, enabled.json()


@pytest.mark.parametrize(
    "connections_api", [{"model_transport": ModelTransport(), "editable": True}], indirect=True
)
async def test_edit_mcp_arguments_is_reapproved_and_sent_once(mcp_agent):
    from tests.runtime.test_edited_approvals import decision, next_review

    fixture, _ = mcp_agent
    app, client, _, session, _, _ = fixture
    accepted = (await create_turn(client, session["id"], "editable-mcp")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed", "succeeded"})
    assert run["status"] == "waiting_approval", run
    approval = (await app.state.approvals.get(run["pending_approval_ids"][0])).model_dump(
        mode="json"
    )
    assert "edit" in approval["allowed_decisions"]
    changed = await decision(client, approval, "edit", "mcp-edit", edited_args={"label": "edited"})
    assert changed.status_code == 200, changed.text
    updated = await next_review(client, run["id"], 2)
    assert updated["high_risk"] is True and updated["allowed_grant_scopes"] == ["none"]
    assert app.state.mcp_test_calls == []
    response = await decision(client, updated, "approve", "mcp-approve")
    assert response.status_code == 200, response.text
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert app.state.mcp_test_calls == ["edited"]


@pytest.mark.parametrize("connections_api", [{"model_transport": ModelTransport()}], indirect=True)
@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_native_agent_mcp_call_waits_for_review_and_preserves_result(mcp_agent, decision):
    fixture, tool = mcp_agent
    app, client, _, session, sent, _ = fixture
    initial = len(sent)
    accepted = (await create_turn(client, session["id"], "mcp-run")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed", "succeeded"})
    assert run["status"] == "waiting_approval", run
    assert len(sent) == initial
    approval = await app.state.approvals.get(run["pending_approval_ids"][0])
    operation = await app.state.operations.get(approval.operation_id)
    assert operation.normalized_action["tool_id"] == tool["id"]
    from tests.runtime.test_native_approvals import decide as answer

    response = await answer(client, approval.model_dump(mode="json"), decision)
    assert response.status_code == 200, response.text
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    operation = await app.state.operations.get(operation.id)
    if decision == "reject":
        assert operation.status == "not_started" and len(sent) == initial
    else:
        assert operation.status == "succeeded" and len(sent) > initial
        artifact = await app.state.artifacts.get(operation.result["artifact_id"])
        data = app.state.artifacts.blobs.read(artifact.digest, artifact.byte_length)
        result = json.loads(data)
        assert result["status"] == "success" and result["name"] == tool["id"]
        assert result["content"][0]["text"] == "ready"
        next_turn = (await create_turn(client, session["id"], "follow-up")).json()
        next_run = await wait_status(client, next_turn["run_id"], {"succeeded", "failed"})
        assert next_run["status"] == "succeeded", next_run
        sent_tool = next(
            item
            for item in app.state.mcp_test_transport.requests[-1]["messages"]
            if item["role"] == "tool"
        )
        assert isinstance(sent_tool["content"], list)
        assert sent_tool["content"][0]["text"] == "ready"


@pytest.mark.parametrize("connections_api", [{"model_transport": ModelTransport()}], indirect=True)
async def test_disabling_tool_while_review_waits_prevents_remote_dispatch(mcp_agent):
    fixture, tool = mcp_agent
    app, client, _, session, sent, _ = fixture
    initial = len(sent)
    accepted = (await create_turn(client, session["id"], "mcp-run")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed", "succeeded"})
    assert run["status"] == "waiting_approval", run
    approval = await app.state.approvals.get(run["pending_approval_ids"][0])
    disabled = await client.patch(
        f"/api/v1/mcp-tools/{tool['id']}",
        json={"enabled": False},
        headers={"If-Match": f'"{tool["version"]}"'},
    )
    assert disabled.status_code == 200
    assert (await decide(client, approval)).status_code == 200
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert len(sent) == initial
    assert (await app.state.operations.get(approval.operation_id)).status == "not_started"


@pytest.mark.parametrize(
    "connections_api",
    [{"model_transport": ModelTransport(), "after_response": lose_tool_response}],
    indirect=True,
)
async def test_lost_remote_response_records_unknown_round_and_does_not_retry(mcp_agent):
    fixture, _ = mcp_agent
    app, client, _, session, sent, _ = fixture
    accepted = (await create_turn(client, session["id"], "lost-response")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed", "succeeded"})
    assert run["status"] == "waiting_approval", run
    approval = await app.state.approvals.get(run["pending_approval_ids"][0])
    assert (await decide(client, approval)).status_code == 200
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "recovery_required", final
    operations = (await client.get(f"/api/v1/runs/{run['id']}/operations")).json()["items"]
    unknown = [item for item in operations if item["status"] == "unknown"]
    assert len(unknown) == 1 and unknown[0]["normalized_action"]["kind"] == "mcp_round"
    requests = [json.loads(item.content) for item in sent if item.method == "POST"]
    assert len([item for item in requests if item.get("method") == "tools/call"]) == 1


@pytest.mark.parametrize("connections_api", [{"model_transport": ModelTransport()}], indirect=True)
async def test_plan_does_not_expose_mcp_tool_without_readonly_annotation(mcp_agent):
    fixture, tool = mcp_agent
    app, client, _, session, sent, _ = fixture
    count = len(sent)
    response = await client.post(
        f"/api/v1/sessions/{session['id']}/turns",
        json={
            "mode": "plan",
            "input": {"content_blocks": [{"type": "text", "text": "Plan this task."}]},
        },
        headers={"Idempotency-Key": "plan"},
    )
    assert response.status_code == 202, response.text
    run = await wait_status(
        client, response.json()["run_id"], {"succeeded", "failed", "waiting_approval"}
    )
    assert run["status"] == "succeeded", run
    assert len(sent) == count
    assert all(
        item["function"]["name"] != tool["id"]
        for item in app.state.mcp_test_transport.requests[-1].get("tools", [])
    )


@pytest.mark.parametrize(
    "connections_api", [{"model_transport": ModelTransport(), "elicitation": True}], indirect=True
)
async def test_recovery_recreates_question_if_worker_stops_after_native_checkpoint(
    mcp_agent, monkeypatch
):
    fixture, _ = mcp_agent
    app, client, _, session, _, _ = fixture
    original = RunInputService.request_question

    async def interrupted(*args, **kwargs):
        raise OSError("Worker stopped before the business question was published.")

    monkeypatch.setattr(RunInputService, "request_question", interrupted)
    accepted = (await create_turn(client, session["id"], "question-gap")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed", "succeeded"})
    assert run["status"] == "waiting_approval", run
    approval = await app.state.approvals.get(run["pending_approval_ids"][0])
    assert (await decide(client, approval)).status_code == 200
    run = await wait_status(client, run["id"], {"recovery_required", "failed", "succeeded"})
    assert run["status"] == "recovery_required", run
    assert app.state.mcp_test_calls == ["prompt"]
    await app.state.dispatcher.stop()
    monkeypatch.setattr(RunInputService, "request_question", original)
    await ExecutionRecovery(app.state.runs, app.state.connections.saver).reconcile()
    recovered = await app.state.runs.get(run["id"])
    assert recovered.status == "waiting_input"
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert len(questions) == 1 and questions[0]["status"] == "pending"
    assert app.state.mcp_test_calls == ["prompt"]


@pytest.mark.parametrize(
    "connections_api", [{"model_transport": ModelTransport(), "elicitation": True}], indirect=True
)
@pytest.mark.parametrize("action", ["accept", "decline", "cancel"])
async def test_mcp_elicitation_replays_confirmed_rounds_without_contacting_server_twice(
    mcp_agent, action
):
    fixture, _ = mcp_agent
    app, client, _, session, _, _ = fixture
    accepted = (await create_turn(client, session["id"], "mcp-run")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed", "succeeded"})
    assert run["status"] == "waiting_approval", run
    approval = await app.state.approvals.get(run["pending_approval_ids"][0])
    assert (await decide(client, approval)).status_code == 200
    run = await wait_status(
        client, run["id"], {"waiting_input", "failed", "succeeded", "recovery_required"}
    )
    assert run["status"] == "waiting_input", run
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert len(questions) == 1 and questions[0]["reason"] == "mcp_elicitation"
    assert app.state.mcp_test_calls == ["prompt"]
    answer = {"action": action, **({"content": {"value": "amber"}} if action == "accept" else {})}
    body = {
        "kind": "answer",
        "expected_generation": run["generation"],
        "question_id": questions[0]["id"],
        "input": {
            "content_blocks": [
                {"type": "text", "text": json.dumps({"responses": {"label": answer}})}
            ]
        },
    }
    response = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        json=body,
        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "answer"},
    )
    assert response.status_code == 202, response.text
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert app.state.mcp_test_calls == ["prompt", "complete"]
    operation = await app.state.operations.get(approval.operation_id)
    artifact, data = await app.state.artifacts.content(operation.result["artifact_id"])
    assert ("amber" if action == "accept" else "declined") in data.decode()
