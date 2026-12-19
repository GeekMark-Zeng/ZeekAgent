"""Isolated MCP startup binds an approved image and session-scoped mount."""

import httpx
import pytest

from tests.api.test_approvals import decide
from tests.integration.mcp_container_engine import DuplexEngine
from tests.integration.test_container_mcp import SERVER
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.execution.internal.application.job_approvals import (
    JobSuspended,
)
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.service.bootstrap import create_app


@pytest.fixture
async def container_api(tmp_path, monkeypatch, request):
    engine = DuplexEngine()
    monkeypatch.setattr(
        "zeekagent.adapters.mcp.internal.integrations.container_mcp.connect_engine",
        lambda _: engine,
    )
    monkeypatch.setenv("MCP_VALUE", "scoped-environment")
    settings = AppSettings(
        data_dir=tmp_path / "data",
        sandbox={
            "enabled": True,
            "image": "sha256:" + "a" * 64,
            "heartbeat_seconds": 1,
        },
    )
    options = getattr(request, "param", {})
    app = create_app(
        settings,
        start_executor=options.get("start_executor", False),
        model_transport=options.get("model_transport"),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app),
            base_url="http://127.0.0.1:8765",
        ) as client,
    ):
        yield app, client, settings, engine


async def create_resources(
    client, *, writable=False, cwd=None, source=SERVER, network_targets=None
):
    definition = {
        "transport": "stdio",
        "command": "/usr/local/bin/python",
        "args": ["-c", source],
        "env": {"MCP_VALUE": "$MCP_VALUE"},
        "execution_mode": "isolated",
    }
    if writable:
        definition["workspace_access"] = "workspace_full"
    if cwd is not None:
        definition["cwd"] = cwd
    if network_targets is not None:
        definition["network_targets"] = network_targets
    response = await client.post(
        "/api/v1/mcp-servers",
        json={
            "name": "container",
            "enabled": True,
            "write_scope": {"scope": "user"},
            "connection": definition,
        },
        headers={"Idempotency-Key": "server"},
    )
    assert response.status_code == 201, response.text
    session = await seed_session(
        client,
        json={
            "workspace_id": None,
            "execution_mode": "isolated",
        },
        headers={"Idempotency-Key": "session"},
    )
    assert session.status_code == 201, session.text
    return response.json(), session.json()


async def connect(client, server, session, key="connect"):
    return await client.post(
        f"/api/v1/mcp-servers/{server['id']}/connections",
        json={
            "session_id": session["id"],
            "execution_context": {"mode": "isolated"},
        },
        headers={"Idempotency-Key": key},
    )


@pytest.mark.parametrize("writable", [False, True])
async def test_container_startup_waits_for_review_and_closes_its_owned_environment(
    container_api, writable
):
    app, client, _, engine = container_api
    server, session = await create_resources(client, writable=writable)
    accepted = await connect(client, server, session)
    assert accepted.status_code == 201, accepted.text
    resource = accepted.json()
    assert resource["execution_context"]["environment_id"].startswith("zeek-mcp-")
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    with pytest.raises(JobSuspended):
        await app.state.mcp_connections.execute(lease)
    assert engine.created == []
    job = await app.state.jobs.get(lease.job.id)
    approval = await app.state.approvals.get(job.approval_ids[0])
    assert approval.target["container"]["read_only"] is (not writable)
    assert "scoped-environment" not in str(approval.normalized_action)
    decision = await decide(client, approval)
    assert decision.status_code == 200, decision.text
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    result = await app.state.mcp_connections.execute(lease)
    await app.state.jobs.finish(lease, "succeeded", result=result)
    assert result.status == "ready"
    current = await app.state.mcp_connections.get(resource["id"])
    assert engine.created[0].options["name"] == current.execution_context.environment_id
    assert all(
        value["mode"] == ("rw" if writable else "ro")
        for value in engine.created[0].options["volumes"].values()
    )
    listing = (await client.get(f"/api/v1/mcp-servers/{server['id']}/tools")).json()["items"]
    assert [item["name"] for item in listing] == ["echo"]
    assert not listing[0]["catalog_approved"]
    duplicate = await connect(client, server, session, "same-target")
    assert duplicate.status_code == 201 and duplicate.json()["job_id"] == resource["job_id"]
    closed = await client.delete(
        f"/api/v1/mcp-servers/{server['id']}/connections",
        params={"session_id": session["id"]},
        headers={"If-Match": f'"{current.version}"'},
    )
    assert closed.status_code == 204, closed.text
    assert engine.created[0].removed and engine.closed
    reopened = await connect(client, server, session, "reconnect")
    assert reopened.status_code == 201, reopened.text
    assert (
        reopened.json()["execution_context"]["environment_id"]
        != current.execution_context.environment_id
    )


@pytest.mark.parametrize("case,code", [("readonly", 403), ("cwd", 422), ("disabled", 503)])
async def test_invalid_container_scope_is_rejected_before_startup(container_api, case, code):
    _, client, settings, engine = container_api
    if case == "disabled":
        settings.sandbox.enabled = False
    server, session = await create_resources(
        client,
        writable=case == "readonly",
        cwd="/outside" if case == "cwd" else None,
    )
    if case == "readonly":
        changed = await client.patch(
            f"/api/v1/sessions/{session['id']}",
            json={"permission_level": "workspace_readonly"},
            headers={"If-Match": f'"{session["version"]}"'},
        )
        assert changed.status_code == 200, changed.text
    response = await connect(client, server, session)
    assert response.status_code == code, response.text
    assert engine.created == []


async def test_image_change_after_review_does_not_launch_another_image(container_api):
    app, client, settings, engine = container_api
    server, session = await create_resources(client)
    accepted = await connect(client, server, session)
    assert accepted.status_code == 201, accepted.text
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    with pytest.raises(JobSuspended):
        await app.state.mcp_connections.execute(lease)
    job = await app.state.jobs.get(lease.job.id)
    approval = await app.state.approvals.get(job.approval_ids[0])
    assert (await decide(client, approval)).status_code == 200
    settings.sandbox.image = "sha256:" + "b" * 64
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    with pytest.raises(ServiceError) as rejected:
        await app.state.mcp_connections.execute(lease)
    assert rejected.value.code == ErrorCode.PERMISSION_DENIED
    assert engine.created == []
