"""MCP server management is versioned, declarative, and recoverable."""

import json
from pathlib import Path

import httpx
import pytest

from tests.api.contracts import assert_design_schema
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.service.bootstrap import create_app


@pytest.fixture
async def mcp_service(tmp_path):
    settings = AppSettings(data_dir=tmp_path / "data")
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            yield app, client, settings


def body(name="example", scope=None):
    return {
        "name": name,
        "connection": {
            "transport": "stdio",
            "command": "not-an-installed-mcp-command",
            "execution_mode": "trusted_local",
            "env": {"TOKEN": "$MCP_TOKEN"},
        },
        "write_scope": scope or {"scope": "user"},
    }


async def test_mcp_crud_keeps_identity_and_other_entries_without_connecting(mcp_service):
    _, client, settings = mcp_service
    created = await client.post(
        "/api/v1/mcp-servers", json=body(), headers={"Idempotency-Key": "create"}
    )
    assert created.status_code == 201, created.text
    server = created.json()
    assert_design_schema("McpServer", server)
    assert not server["enabled"] and server["connection"]["env"]["TOKEN"] == "$MCP_TOKEN"
    assert (await client.get(created.headers["Location"])).json() == server
    assert (
        await client.post("/api/v1/mcp-servers", json=body(), headers={"Idempotency-Key": "create"})
    ).json() == server
    other = await client.post(
        "/api/v1/mcp-servers", json=body("other"), headers={"Idempotency-Key": "other"}
    )
    assert other.status_code == 201
    changed = await client.patch(
        created.headers["Location"],
        json={"name": "renamed", "enabled": True},
        headers={"If-Match": '"1"'},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["id"] == server["id"] and changed.json()["name"] == "renamed"
    stale = await client.delete(created.headers["Location"], headers={"If-Match": '"1"'})
    assert stale.status_code == 412
    removed = await client.delete(
        created.headers["Location"], headers={"If-Match": changed.headers["ETag"]}
    )
    assert removed.status_code == 204, removed.text
    page = await client.get("/api/v1/mcp-servers")
    assert_design_schema("McpServerPage", page.json())
    assert [item["name"] for item in page.json()["items"]] == ["other"]
    assert set(json.loads((settings.data_dir / "mcp.json").read_text())["mcpServers"]) == {"other"}
    assert (await client.get(created.headers["Location"])).status_code == 404


async def test_project_override_masks_global_server_and_removal_restores_it(mcp_service, tmp_path):
    _, client, _ = mcp_service
    project = tmp_path / "project"
    project.mkdir()
    workspace = (
        await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(project)},
            headers={"Idempotency-Key": "workspace"},
        )
    ).json()
    global_server = (
        await client.post("/api/v1/mcp-servers", json=body(), headers={"Idempotency-Key": "global"})
    ).json()
    local = await client.post(
        "/api/v1/mcp-servers",
        json=body(scope={"scope": "workspace", "workspace_id": workspace["id"]}),
        headers={"Idempotency-Key": "local"},
    )
    assert local.status_code == 201, local.text
    assert Path(local.json()["source"]["path"]) == project / ".zeek" / "mcp.json"
    endpoint = "/api/v1/mcp-servers?workspace_id=" + workspace["id"]
    assert [item["id"] for item in (await client.get(endpoint)).json()["items"]] == [
        local.json()["id"]
    ]
    assert (
        await client.delete(local.headers["Location"], headers={"If-Match": local.headers["ETag"]})
    ).status_code == 204
    assert [item["id"] for item in (await client.get(endpoint)).json()["items"]] == [
        global_server["id"]
    ]


async def test_creation_recovers_after_source_write_without_duplicate_identity(
    mcp_service, monkeypatch
):
    app, client, settings = mcp_service
    original = app.state.mcp_servers.finalize

    async def unavailable(transaction, payload):
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Injected publication interruption.", 409)

    monkeypatch.setattr(app.state.mcp_servers, "finalize", unavailable)
    failed = await client.post(
        "/api/v1/mcp-servers", json=body(), headers={"Idempotency-Key": "recover"}
    )
    assert failed.status_code == 409
    stored = json.loads((settings.data_dir / "mcp.json").read_text())["mcpServers"]["example"]["id"]
    monkeypatch.setattr(app.state.mcp_servers, "finalize", original)
    recovered = await client.post(
        "/api/v1/mcp-servers", json=body(), headers={"Idempotency-Key": "recover"}
    )
    assert recovered.status_code == 201 and recovered.json()["id"] == stored
    assert len((await client.get("/api/v1/mcp-servers")).json()["items"]) == 1


async def test_bearer_auth_and_secret_reference_validation_match_the_design(mcp_service):
    _, client, _ = mcp_service
    request = {
        **body(),
        "connection": {
            "transport": "streamable_http",
            "url": "https://example.com/mcp",
            "auth": {"type": "bearer", "credential_ref": "credential"},
        },
    }
    created = await client.post(
        "/api/v1/mcp-servers", json=request, headers={"Idempotency-Key": "bearer"}
    )
    assert created.status_code == 201
    assert created.json()["authorization_status"] == "required"
    assert_design_schema("McpServer", created.json())
    request["connection"]["headers"] = {"Authorization": "Bearer persisted-secret"}
    rejected = await client.post(
        "/api/v1/mcp-servers", json=request, headers={"Idempotency-Key": "secret"}
    )
    assert rejected.status_code == 422
    assert "persisted-secret" not in rejected.text


async def test_invalid_external_mcp_source_is_visible_in_health_until_repaired(mcp_service):
    _, client, settings = mcp_service
    path = settings.data_dir / "mcp.json"
    path.write_text('{"mcpServers": {"duplicate": {}, "duplicate": {}}}')
    rejected = await client.get("/api/v1/mcp-servers")
    assert rejected.status_code == 503
    assert (await client.get("/api/v1/health")).json()["status"] == "degraded"
    path.write_text('{"mcpServers": {}}')
    assert (await client.get("/api/v1/mcp-servers")).json()["items"] == []
    assert (await client.get("/api/v1/health")).json()["status"] == "ok"
