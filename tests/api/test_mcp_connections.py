"""MCP connection APIs require approval before discovery and explicit catalog enablement."""

import asyncio

import httpx
import httpx2
import pytest
from fastmcp import FastMCP
from fastmcp.utilities.asgi_transport import StreamingASGITransport

from tests.api.contracts import assert_design_schema
from tests.api.test_approvals import decide
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.execution.internal.application.job_approvals import (
    JobSuspended,
)
from zeekagent.config import AppSettings
from zeekagent.service.bootstrap import create_app


@pytest.fixture
async def connections_api(tmp_path, request):
    server = FastMCP("Managed HTTP MCP")

    @server.tool
    def ping() -> str:
        """Return a liveness reply."""
        return "ready"

    remote = server.http_app(path="/mcp", json_response=True, stateless_http=True)
    # Catalog subscriptions return a live event stream before tools/list can start.
    backend = StreamingASGITransport(remote)
    sent = []

    class Observe(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request):
            sent.append(request)
            response = await backend.handle_async_request(request)
            callback = options.get("after_response") if isinstance(options, dict) else None
            if callback is not None:
                callback(request, response)
            return response

    options = getattr(request, "param", False)
    model_transport = options.get("model_transport") if isinstance(options, dict) else None
    app = create_app(
        AppSettings(data_dir=tmp_path / "data"),
        start_executor=bool(options),
        mcp_transport=Observe(),
        model_transport=model_transport,
    )
    entered, stop = asyncio.Event(), asyncio.Event()

    async def run_server():
        async with remote.router.lifespan_context(remote), backend:
            entered.set()
            await stop.wait()

    owner = asyncio.create_task(run_server())
    await asyncio.wait_for(entered.wait(), 5)
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
            ) as client,
        ):
            resource = (
                await client.post(
                    "/api/v1/mcp-servers",
                    json={
                        "name": "example",
                        "enabled": True,
                        "connection": {
                            "transport": "streamable_http",
                            "url": "http://example.com/mcp",
                            "auth": {"type": "none"},
                        },
                        "write_scope": {"scope": "user"},
                    },
                    headers={"Idempotency-Key": "server"},
                )
            ).json()
            session = (
                await seed_session(
                    client,
                    json={"workspace_id": None, "execution_mode": "trusted_local"},
                    headers={"Idempotency-Key": "session"},
                )
            ).json()
            yield app, client, resource, session, sent, server
    finally:
        stop.set()
        await owner


async def connect(fixture, key="connect"):
    _, client, server, session, _, *_ = fixture
    response = await client.post(
        f"/api/v1/mcp-servers/{server['id']}/connections",
        json={"session_id": session["id"], "execution_context": {"mode": "trusted_local"}},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    assert_design_schema("McpConnection", response.json())
    return response.json()


async def wait_review(fixture):
    app, _, _, _, sent, *_ = fixture
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    with pytest.raises(JobSuspended):
        await app.state.mcp_connections.execute(lease)
    job = await app.state.jobs.get(lease.job.id)
    assert job.status == "waiting_approval" and len(job.approval_ids) == 1
    assert sent == []
    return await app.state.approvals.get(job.approval_ids[0])


async def finish_connection(fixture):
    app, _, _, _, _, *_ = fixture
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    result = await app.state.mcp_connections.execute(lease)
    job = await app.state.jobs.finish(lease, "succeeded", result=result)
    assert_design_schema("Job", job.model_dump(mode="json"))
    return await app.state.mcp_connections.get(result.connection_id)


@pytest.mark.parametrize("connections_api", [True], indirect=True)
async def test_approval_precedes_http_and_catalog_requires_matching_digest(connections_api):
    app, client, server, session, sent, *_ = connections_api
    accepted = await connect(connections_api)
    assert (await connect(connections_api)) == accepted
    assert not sent
    for _ in range(500):
        job = await app.state.jobs.get(accepted["job_id"])
        if job.status == "waiting_approval":
            break
        await asyncio.sleep(0.01)
    assert job.status == "waiting_approval", job
    assert not sent
    approval = await app.state.approvals.get(job.approval_ids[0])
    assert (await decide(client, approval)).json()["resume_queued"]
    for _ in range(500):
        job = await app.state.jobs.get(accepted["job_id"])
        if job.status in {"succeeded", "failed", "recovery_required"}:
            break
        await asyncio.sleep(0.01)
    assert job.status == "succeeded", job
    assert_design_schema("Job", job.model_dump(mode="json"))
    connection = await app.state.mcp_connections.get(accepted["id"])
    assert connection.status == "ready" and sent
    assert connection.protocol_version is not None
    tools = await client.get(f"/api/v1/mcp-servers/{server['id']}/tools")
    assert_design_schema("McpToolPage", tools.json())
    tool = tools.json()["items"][0]
    assert tool["name"] == "ping" and not tool["enabled"] and not tool["catalog_approved"]
    missing = await client.patch(
        f"/api/v1/mcp-tools/{tool['id']}",
        json={"enabled": True},
        headers={"If-Match": f'"{tool["version"]}"'},
    )
    assert missing.status_code == 409
    enabled = await client.patch(
        f"/api/v1/mcp-tools/{tool['id']}",
        json={"enabled": True, "catalog_digest": tool["catalog_digest"]},
        headers={"If-Match": f'"{tool["version"]}"'},
    )
    assert enabled.status_code == 200 and enabled.json()["catalog_approved"] is True
    assert_design_schema("McpTool", enabled.json())
    closed = await client.delete(
        f"/api/v1/mcp-servers/{server['id']}/connections",
        params={"session_id": session["id"]},
        headers={"If-Match": f'"{connection.version}"'},
    )
    assert closed.status_code == 204, closed.text
    assert (await app.state.mcp_connections.get(connection.id)).status == "disconnected"


async def test_close_while_waiting_cancels_job_and_does_not_contact_the_server(connections_api):
    app, client, server, session, sent, *_ = connections_api
    connection = await connect(connections_api)
    approval = await wait_review(connections_api)
    current = await app.state.mcp_connections.get(connection["id"])
    closed = await client.delete(
        f"/api/v1/mcp-servers/{server['id']}/connections",
        params={"session_id": session["id"]},
        headers={"If-Match": f'"{current.version}"'},
    )
    assert closed.status_code == 204
    assert (await app.state.jobs.get(connection["job_id"])).status == "cancelled"
    assert (await app.state.approvals.get(approval.id)).status == "superseded"
    assert not sent


async def test_different_clients_share_one_pending_connection_and_job(connections_api):
    first = await connect(connections_api, "first")
    second = await connect(connections_api, "second")
    assert second["id"] == first["id"] and second["job_id"] == first["job_id"]


async def test_active_connection_blocks_server_deletion_and_disable_closes_it(connections_api):
    app, client, server, _, _, *_ = connections_api
    await connect(connections_api)
    approval = await wait_review(connections_api)
    await decide(client, approval)
    connection = await finish_connection(connections_api)
    removed = await client.delete(
        f"/api/v1/mcp-servers/{server['id']}", headers={"If-Match": f'"{server["version"]}"'}
    )
    assert removed.status_code == 409
    disabled = await client.patch(
        f"/api/v1/mcp-servers/{server['id']}",
        json={"enabled": False},
        headers={"If-Match": f'"{server["version"]}"'},
    )
    assert disabled.status_code == 200, disabled.text
    assert (await app.state.mcp_connections.get(connection.id)).status == "disconnected"
    removed = await client.delete(
        f"/api/v1/mcp-servers/{server['id']}", headers={"If-Match": disabled.headers["ETag"]}
    )
    assert removed.status_code == 204, removed.text


async def test_close_after_approval_but_before_startup_cannot_reopen_the_connection(
    connections_api, monkeypatch
):
    app, client, server, session, sent, *_ = connections_api
    accepted = await connect(connections_api)
    approval = await wait_review(connections_api)
    await decide(client, approval)
    original = app.state.job_approvals.wait

    async def close_at_boundary(lease, approval_id):
        await original(lease, approval_id)
        current = await app.state.mcp_connections.get(accepted["id"])
        response = await client.delete(
            f"/api/v1/mcp-servers/{server['id']}/connections",
            params={"session_id": session["id"]},
            headers={"If-Match": f'"{current.version}"'},
        )
        assert response.status_code == 204

    monkeypatch.setattr(app.state.job_approvals, "wait", close_at_boundary)
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    from zeekagent.domain.errors import ServiceError

    with pytest.raises(ServiceError) as rejected:
        await app.state.mcp_connections.execute(lease)
    assert rejected.value.status_code == 409 and sent == []
    assert (await app.state.operations.get(approval.operation_id)).status == "not_started"
    await app.state.jobs.finish(lease, "failed")


async def test_changed_remote_catalog_invalidates_previous_tool_confirmation(connections_api):
    app, client, server, session, sent, remote = connections_api
    await connect(connections_api)
    await decide(client, await wait_review(connections_api))
    first = await finish_connection(connections_api)
    endpoint = f"/api/v1/mcp-servers/{server['id']}/tools"
    old = (await client.get(endpoint)).json()["items"][0]
    enabled = await client.patch(
        f"/api/v1/mcp-tools/{old['id']}",
        json={"enabled": True, "catalog_digest": old["catalog_digest"]},
        headers={"If-Match": f'"{old["version"]}"'},
    )
    assert enabled.status_code == 200
    await client.delete(
        f"/api/v1/mcp-servers/{server['id']}/connections",
        params={"session_id": session["id"]},
        headers={"If-Match": f'"{first.version}"'},
    )

    @remote.tool
    def extra(value: int) -> dict[str, int]:
        """Return an extra structured value."""
        return {"value": value}

    sent.clear()
    await connect(connections_api, "changed-catalog")
    await decide(client, await wait_review(connections_api), key="second-approval")
    await finish_connection(connections_api)
    tools = (await client.get(endpoint)).json()["items"]
    assert {tool["name"] for tool in tools} == {"ping", "extra"}
    assert all(not tool["enabled"] and not tool["catalog_approved"] for tool in tools)
    current = next(tool for tool in tools if tool["id"] == old["id"])
    assert current["catalog_digest"] != old["catalog_digest"]
    stale = await client.patch(
        f"/api/v1/mcp-tools/{current['id']}",
        json={"enabled": True, "catalog_digest": old["catalog_digest"]},
        headers={"If-Match": f'"{current["version"]}"'},
    )
    assert stale.status_code == 409


async def test_claimed_but_unstarted_connection_job_can_recover_without_contacting_server(
    connections_api,
):
    app, _, _, _, sent, *_ = connections_api
    connection = await connect(connections_api)
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    assert lease.job.id == connection["job_id"]
    recovered = await app.state.jobs.recover_interrupted()
    assert recovered[0].status == "queued"
    assert (await wait_review(connections_api)).job_id == lease.job.id
    assert not sent


@pytest.mark.parametrize("outcome", ["confirmed_succeeded", "confirmed_not_executed"])
async def test_unknown_startup_result_blocks_new_connection_until_reconciled(
    connections_api, outcome
):
    app, client, server, session, sent, *_ = connections_api
    accepted = await connect(connections_api)
    approval = await wait_review(connections_api)
    await decide(client, approval)
    calls = []

    def unavailable(request):
        calls.append(request)
        return httpx2.Response(503)

    working_transport = app.state.mcp_connections.transport
    app.state.mcp_connections.transport = httpx2.MockTransport(unavailable)
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    from zeekagent.domain.errors import ErrorCode, ServiceError

    with pytest.raises(ServiceError) as failed:
        await app.state.mcp_connections.execute(lease)
    assert failed.value.code == ErrorCode.OPERATION_RESULT_UNKNOWN and calls
    assert (await app.state.operations.get(approval.operation_id)).status == "unknown"
    job = await app.state.jobs.finish(lease, "recovery_required")
    retried = await client.post(
        f"/api/v1/mcp-servers/{server['id']}/connections",
        json={"session_id": session["id"], "execution_context": {"mode": "trusted_local"}},
        headers={"Idempotency-Key": "unsafe-retry"},
    )
    assert retried.status_code == 409
    assert retried.json()["error"]["code"] == "operation_result_unknown"
    from tests.api.test_job_resume import resume
    from tests.api.test_operations import evidence

    artifact = await evidence(client)
    current = await app.state.operations.get(approval.operation_id)
    resolved = await client.post(
        f"/api/v1/operations/{current.id}/resolutions",
        headers={"If-Match": f'"{current.version}"', "Idempotency-Key": "resolve"},
        json={
            "expected_version": current.version,
            "action_digest": current.action_digest,
            "outcome": outcome,
            "result": {"connection_id": accepted["id"], "status": "ready"}
            if outcome == "confirmed_succeeded"
            else None,
            "evidence_artifact_ids": [artifact["id"]],
            "note": "Verified MCP startup outcome.",
        },
    )
    assert resolved.status_code == 200, resolved.text
    app.state.mcp_connections.transport = working_transport
    assert (await resume(client, job)).status_code == 202
    retried = await app.state.jobs.claim_next({"mcp_connection"})
    result = await app.state.mcp_connections.execute(retried)
    expected = "disconnected" if outcome == "confirmed_succeeded" else "ready"
    assert result.status == expected
    assert (await app.state.mcp_connections.get(result.connection_id)).status == expected
    assert bool(sent) == (outcome == "confirmed_not_executed")
    await app.state.jobs.finish(retried, "succeeded", result=result)


async def test_preflight_failure_does_not_mark_the_startup_operation_as_executed(
    connections_api, monkeypatch
):
    monkeypatch.delenv("UNCONFIGURED_MCP_TEST_KEY", raising=False)
    app, client, server, _, sent, *_ = connections_api
    changed = await client.patch(
        f"/api/v1/mcp-servers/{server['id']}",
        json={
            "connection": {
                "transport": "streamable_http",
                "url": "http://example.com/mcp",
                "headers": {"X-Api-Key": "$UNCONFIGURED_MCP_TEST_KEY"},
                "auth": {"type": "none"},
            }
        },
        headers={"If-Match": f'"{server["version"]}"'},
    )
    assert changed.status_code == 200
    await connect(connections_api)
    approval = await wait_review(connections_api)
    await decide(client, approval)
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    from zeekagent.domain.errors import ErrorCode, ServiceError

    with pytest.raises(ServiceError) as failed:
        await app.state.mcp_connections.execute(lease)
    assert failed.value.code == ErrorCode.ENV_MISSING
    assert (
        not sent and (await app.state.operations.get(approval.operation_id)).status == "not_started"
    )
    await app.state.jobs.finish(lease, "failed")
