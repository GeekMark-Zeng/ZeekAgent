"""Writable MCP connections cannot become false stable input or verification evidence."""

import asyncio

import pytest

from tests.api.test_approvals import decide
from tests.api.test_forks import preview
from tests.api.test_mcp_container_connections import connect, create_resources
from tests.api.test_mcp_container_connections import container_api as container_api
from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import binding
from tests.runtime.test_mcp_tools import ModelTransport
from tests.session_seeds import seed_session
from zeekagent.domain.resources import Message


class BlockingModel(ModelTransport):
    before_request = None

    async def handle_async_request(self, request):
        if self.before_request is not None:
            await self.before_request()
        return await super().handle_async_request(request)


async def job_status(app, identifier, statuses):
    for _ in range(500):
        job = await app.state.jobs.get(identifier)
        if job.status in statuses:
            return job
        await asyncio.sleep(0.01)
    raise AssertionError(job)


@pytest.mark.parametrize(
    "container_api",
    [{"start_executor": True, "model_transport": BlockingModel({"text": "hello"})}],
    indirect=True,
)
@pytest.mark.parametrize("baseline_prepared", [False, True])
async def test_writable_connection_blocks_capture_and_preserves_completed_tool_receipts(
    container_api, tmp_path, baseline_prepared, request
):
    app, client, _, engine = container_api
    server, _ = await create_resources(client, writable=True)
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["model_profiles"][0]["context_window_tokens"] = (
        32768 + definition["model_profiles"][0]["max_output_tokens"]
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
    ready, release = asyncio.Event(), asyncio.Event()
    model = request.node.callspec.params["container_api"]["model_transport"]
    if baseline_prepared:
        connection = await app.state.mcp_connections.get(accepted.json()["id"])
        closed = await client.delete(
            f"/api/v1/mcp-servers/{server['id']}/connections",
            params={"session_id": session["id"]},
            headers={"If-Match": f'"{connection.version}"'},
        )
        assert closed.status_code == 204, closed.text

        async def wait_after_baseline():
            ready.set()
            await release.wait()

        model.before_request = wait_after_baseline
    accepted = await create_turn(client, session["id"], "call")
    assert accepted.status_code == 202, accepted.text
    if baseline_prepared:
        try:
            await asyncio.wait_for(ready.wait(), 8)
            reconnect = await connect(client, server, session, key="after-baseline")
            assert reconnect.status_code == 201, reconnect.text
            startup = await job_status(
                app, reconnect.json()["job_id"], {"waiting_approval", "failed"}
            )
            assert startup.status == "waiting_approval", startup
            approval = await app.state.approvals.get(startup.approval_ids[0])
            assert (await decide(client, approval, key="restart")).status_code == 200
            startup = await job_status(app, startup.id, {"succeeded", "failed"})
            assert startup.status == "succeeded", startup
        finally:
            model.before_request = None
            release.set()
    run = await wait_status(
        client,
        accepted.json()["run_id"],
        {"waiting_approval", "succeeded", "failed", "recovery_required", "paused"},
    )
    if not baseline_prepared:
        assert run["status"] == "failed", run
        assert "Close writable MCP connections" in run["reason"]
        assert (root / "file.txt").read_text(encoding="utf-8") == "Original contents"
        return
    assert run["status"] == "waiting_approval", run
    approval = await app.state.approvals.get(run["pending_approval_ids"][0])
    assert (await decide(client, approval, key="tool")).status_code == 200
    finished = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert finished["status"] == "failed", finished
    assert "Stable verification inputs are unavailable" in finished["reason"]
    operations = await client.get(f"/api/v1/runs/{run['id']}/operations")
    assert operations.status_code == 200, operations.text
    calls = [
        item
        for item in operations.json()["items"]
        if item["normalized_action"]["kind"] == "mcp_tool"
    ]
    assert len(calls) == 1 and calls[0]["status"] == "succeeded"
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    assert "scoped-environment:hello" in str(history)
    boundary = await preview(client, session["id"], Message.model_validate(history[-1]))
    assert boundary["file_snapshot_ref"] is None
    assert (root / "file.txt").read_text(encoding="utf-8") == "Original contents"
    assert (
        engine.created and engine.created[0].options["volumes"][copy["root_path"]]["mode"] == "rw"
    )
    connection = await app.state.mcp_connections.get(reconnect.json()["id"])
    closed = await client.delete(
        f"/api/v1/mcp-servers/{server['id']}/connections",
        params={"session_id": session["id"]},
        headers={"If-Match": f'"{connection.version}"'},
    )
    assert closed.status_code == 204, closed.text
    resumed = await client.post(
        f"/api/v1/runs/{run['id']}/resume",
        headers={
            "If-Match": f'"{finished["version"]}"',
            "Idempotency-Key": "continue-verification",
        },
        json={
            "expected_version": finished["version"],
            "expected_generation": finished["generation"],
            "action": "continue",
            "checkpoint_ref": finished["checkpoint_ref"],
        },
    )
    # Closing an opaque writer does not prove the historical bytes at the checkpoint.
    assert resumed.status_code == 409, resumed.text
    assert resumed.json()["error"]["details"]["reason"] == "file_boundary_unavailable"
    operations = await client.get(f"/api/v1/runs/{run['id']}/operations")
    assert operations.status_code == 200, operations.text
    assert [
        item["id"]
        for item in operations.json()["items"]
        if item["normalized_action"]["kind"] == "mcp_tool"
    ] == [calls[0]["id"]]
