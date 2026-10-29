"""Verify legacy MCP SSE over a real owned loopback socket and native client transport."""

import asyncio
import base64
import hashlib
import socket
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import uvicorn
from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from tests.persistence.test_credentials import MemoryVault
from tests.persistence.test_credentials import database as database
from tests.persistence.test_credentials import service as service
from zeekagent.config import AppSettings
from zeekagent.domain.mcp import HttpConnectionConfig
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_session import McpSession
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_transports import native_client
from zeekagent.modules.service.bootstrap import create_app


class LocalServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self):
        yield


@pytest.fixture
async def sse_server():
    server = FastMCP("Legacy SSE verification")
    app = server.http_app(path="/sse", transport="sse")
    observed = {"opened": 0, "active": 0, "headers": [], "interceptor": None}
    closed = asyncio.Event()

    async def tracked(scope, receive, send):
        if scope["type"] == "http" and observed["interceptor"]:
            intercepted = await observed["interceptor"](scope, receive)
            if intercepted is not None:
                await intercepted(scope, receive, send)
                return
        is_stream = scope["type"] == "http" and scope["method"] == "GET" and scope["path"] == "/sse"
        if scope["type"] == "http":
            observed["headers"].append(dict(scope["headers"]))
        if is_stream:
            observed["opened"] += 1
            observed["active"] += 1
        try:
            await app(scope, receive, send)
        finally:
            if is_stream:
                observed["active"] -= 1
                closed.set()

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    address = listener.getsockname()
    host = LocalServer(
        uvicorn.Config(
            tracked,
            host="127.0.0.1",
            port=address[1],
            log_config=None,
            access_log=False,
            lifespan="on",
            timeout_graceful_shutdown=3,
        )
    )
    owner = asyncio.create_task(host.serve(sockets=[listener]))
    try:
        for _ in range(500):
            if host.started or owner.done():
                break
            await asyncio.sleep(0.01)
        assert host.started
        yield server, f"http://127.0.0.1:{address[1]}/sse", observed, closed
    finally:
        host.should_exit = True
        await asyncio.wait_for(owner, 5)
        listener.close()


async def test_native_legacy_sse_reuses_one_stream_and_releases_it_after_close(sse_server, service):
    server, url, observed, closed = sse_server

    @server.tool
    def add(left: int, right: int) -> dict[str, int]:
        """Add two integers."""
        return {"sum": left + right}

    async def authorize():
        return None

    client = await native_client(
        HttpConnectionConfig(
            transport="sse", url=url, auth={"type": "none"}, headers={"X-Zeek-Test": "visible"}
        ),
        service,
        None,
        authorize,
    )
    async with McpSession(client) as session:
        assert session.protocol_version is not None
        assert [tool["name"] for tool in session.catalog()] == ["add"]
        first = await session.invoke("add", {"left": 2, "right": 3}, "first")
        second = await session.invoke("add", {"left": 7, "right": 4}, "second")
        assert first.artifact["structured_content"] == {"sum": 5}
        assert second.artifact["structured_content"] == {"sum": 11}
        assert observed["opened"] == 1 and observed["active"] == 1
        assert all(headers.get(b"x-zeek-test") == b"visible" for headers in observed["headers"])
    await asyncio.wait_for(closed.wait(), 3)
    assert observed["opened"] == 1 and observed["active"] == 0


async def test_legacy_sse_cancellation_reaches_server_without_reopening_connection(
    sse_server, service
):
    server, url, observed, _ = sse_server
    entered, stopped, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls = []

    @server.tool
    async def hold() -> str:
        """Wait for cancellation."""
        calls.append("hold")
        entered.set()
        try:
            await release.wait()
            return "released"
        finally:
            stopped.set()

    @server.tool
    def ping() -> str:
        """Return a liveness reply."""
        return "ready"

    async def authorize():
        return None

    client = await native_client(
        HttpConnectionConfig(transport="sse", url=url, auth={"type": "none"}),
        service,
        None,
        authorize,
    )
    async with McpSession(client) as session:
        pending = asyncio.create_task(session.invoke("hold", {}, "held"))
        await asyncio.wait_for(entered.wait(), 3)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        await asyncio.wait_for(stopped.wait(), 3)
        assert "ready" in str((await session.invoke("ping", {}, "after-cancel")).content)
        assert calls == ["hold"] and observed["opened"] == 1


async def test_oauth_pkce_completes_over_a_real_legacy_sse_connection(sse_server, tmp_path):
    server, url, observed, closed = sse_server
    challenge = None
    exchanges = []

    @server.tool
    def ping() -> str:
        """Return a liveness reply."""
        return "ready"

    async def authentication(scope, receive):
        path = scope["path"]
        if path == "/token":
            body = parse_qs((await Request(scope, receive).body()).decode())
            exchanges.append(body)
            assert body["code"] == ["sse-code"]
            assert body["client_id"] == ["sse-client"]
            verifier = body["code_verifier"][0]
            assert (
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .decode()
                .rstrip("=")
                == challenge
            )
            return JSONResponse(
                {
                    "access_token": "sse-secret",
                    "refresh_token": "sse-refresh",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                }
            )
        if path == "/sse" or path.startswith("/messages"):
            if dict(scope["headers"]).get(b"authorization") != b"Bearer sse-secret":
                return Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})
        return None

    observed["interceptor"] = authentication
    base = url.removesuffix("/sse")
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        app.state.credentials.vault = MemoryVault()
        resource = await client.post(
            "/api/v1/mcp-servers",
            json={
                "name": "sse-oauth",
                "enabled": True,
                "write_scope": {"scope": "user"},
                "connection": {
                    "transport": "sse",
                    "url": url,
                    "auth": {
                        "type": "oauth2",
                        "client_id": "sse-client",
                        "authorization_url": base + "/authorize",
                        "token_url": base + "/token",
                    },
                },
            },
            headers={"Idempotency-Key": "server"},
        )
        assert resource.status_code == 201, resource.text
        created = await client.post(
            f"/api/v1/mcp-servers/{resource.json()['id']}/authorizations",
            json={},
            headers={"Idempotency-Key": "authorize"},
        )
        assert created.status_code == 201, created.text
        for _ in range(500):
            value = (await client.get(created.headers["Location"])).json()
            if value["status"] != "pending" or value["authorization_url"]:
                break
            await asyncio.sleep(0.01)
        assert value["status"] == "pending" and value["authorization_url"], value
        query = parse_qs(urlsplit(value["authorization_url"]).query)
        challenge = query["code_challenge"][0]
        result = await client.get(
            urlsplit(value["callback_url"]).path,
            params={"code": "sse-code", "state": query["state"][0]},
        )
        assert result.status_code == 200 and result.json()["status"] == "authorized", result.text
        assert len(exchanges) == 1
        await asyncio.wait_for(closed.wait(), 3)
        assert observed["opened"] == 1 and observed["active"] == 0
