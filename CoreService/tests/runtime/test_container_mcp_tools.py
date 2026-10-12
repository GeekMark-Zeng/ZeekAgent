"""A writable isolated MCP call resumes approval and completes copy snapshot capture."""

import asyncio
import json

import httpx2
import pytest

from tests.api.test_approvals import decide
from tests.api.test_forks import preview
from tests.api.test_mcp_container_connections import connect, create_resources
from tests.api.test_mcp_container_connections import container_api as container_api
from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import binding, chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.session_seeds import seed_session
from zeekagent.domain.resources import Message


class Model(httpx2.AsyncBaseTransport):
    async def handle_async_request(self, request):
        value = json.loads(request.content)
        tool = next(
            (
                item["function"]["name"]
                for item in value.get("tools", [])
                if item["function"]["name"].startswith("mcp_tool_")
            ),
            None,
        )
        result = (
            tool_stream([(tool, {"text": "hello"})])
            if tool and not any(item["role"] == "tool" for item in value["messages"])
            else chat_stream()
        )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=result.encode()
        )


async def job_status(app, identifier, statuses):
    for _ in range(500):
        job = await app.state.jobs.get(identifier)
        if job.status in statuses:
            return job
        await asyncio.sleep(0.01)
    raise AssertionError(job)


@pytest.mark.parametrize(
    "container_api", [{"start_executor": True, "model_transport": Model()}], indirect=True
)
async def test_writable_container_tool_finishes_without_reentering_the_copy_lock(
    container_api, tmp_path
):
    app, client, _, engine = container_api
    server, _ = await create_resources(client, writable=True)
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["model_profiles"][0]["context_window_tokens"] = (
        16384 + definition["model_profiles"][0]["max_output_tokens"]
    )
    provider = await client.post(
        "/api/v1/providers",
        json={
            "write_scope": {"scope": "user"},
            "enabled": True,
            "definition": definition,
        },
        headers={"Idempotency-Key": "provider"},
    )
    assert provider.status_code == 201, provider.text
    root = tmp_path / "project"
    root.mkdir()
    (root / "file.txt").write_text("Original contents", encoding="utf-8")
    workspace = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "workspace"},
    )
    assert workspace.status_code == 201, workspace.text
    response = await seed_session(
        client,
        json={
            "workspace_id": workspace.json()["id"],
            "execution_mode": "isolated",
            "model_ref": "test/test-model",
        },
        headers={"Idempotency-Key": "workspace-session"},
    )
    assert response.status_code == 201, response.text
    session = response.json()
    for _ in range(500):
        copy = (await client.get(f"/api/v1/working-copies/{session['working_copy_id']}")).json()
        if copy["status"] == "ready":
            break
        await asyncio.sleep(0.01)
    assert copy["status"] == "ready", copy
    accepted = await connect(client, server, session)
    assert accepted.status_code == 201, accepted.text
    job = await job_status(app, accepted.json()["job_id"], {"waiting_approval", "failed"})
    assert job.status == "waiting_approval", job
    approval = await app.state.approvals.get(job.approval_ids[0])
    assert (await decide(client, approval, key="startup")).status_code == 200
    job = await job_status(app, job.id, {"succeeded", "failed", "recovery_required"})
    assert job.status == "succeeded", job
    tool = (await client.get(f"/api/v1/mcp-servers/{server['id']}/tools")).json()["items"][0]
    enabled = await client.patch(
        f"/api/v1/mcp-tools/{tool['id']}",
        json={"enabled": True, "catalog_digest": tool["catalog_digest"]},
        headers={"If-Match": f'"{tool["version"]}"'},
    )
    assert enabled.status_code == 200, enabled.text
    accepted = await create_turn(client, session["id"], "call")
    assert accepted.status_code == 202, accepted.text
    run = await wait_status(
        client,
        accepted.json()["run_id"],
        {"waiting_approval", "succeeded", "failed", "recovery_required", "paused"},
    )
    assert run["status"] == "waiting_approval", run
    approval = await app.state.approvals.get(run["pending_approval_ids"][0])
    assert (await decide(client, approval, key="tool")).status_code == 200
    finished = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert finished["status"] == "succeeded", finished
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    assert "scoped-environment:hello" in str(history)
    boundary = await preview(client, session["id"], Message.model_validate(history[-1]))
    assert boundary["file_snapshot_ref"] is None
    assert (root / "file.txt").read_text(encoding="utf-8") == "Original contents"
    assert (
        engine.created and engine.created[0].options["volumes"][copy["root_path"]]["mode"] == "rw"
    )
