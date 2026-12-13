"""Native HTTP MCP calls use current credentials and cannot bypass target authorization."""

import sys

import httpx2
import pytest
from fastmcp import FastMCP
from fastmcp.utilities.asgi_transport import StreamingASGITransport
from mcp.shared.exceptions import MCPError

from tests.persistence.test_credentials import database as database
from tests.persistence.test_credentials import service as service
from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.credentials import EnvironmentCredentialCreate
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import HttpConnectionConfig, StdioConnectionConfig
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_session import McpSession
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_transports import (
    McpRequestAuth,
    native_client,
)


async def approved():
    pass


async def test_native_http_mcp_uses_rotated_credentials_on_a_held_connection(service, monkeypatch):
    monkeypatch.setenv("MCP_TOKEN", "first-token")
    credential = await service.create(
        EnvironmentCredentialCreate(
            source="env",
            kind="mcp_token",
            env_var="MCP_TOKEN",
            write_scope=WriteScope(scope="user"),
        ),
        "mcp",
    )
    server = FastMCP("Native HTTP transport")

    @server.tool
    def ping() -> str:
        """Return a liveness reply."""
        return "ready"

    app = server.http_app(path="/mcp", json_response=True, stateless_http=True)
    requests = []
    backend = StreamingASGITransport(app)

    class Observe(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request):
            requests.append(request.headers.get("authorization"))
            return await backend.handle_async_request(request)

    definition = HttpConnectionConfig.model_validate(
        {
            "transport": "streamable_http",
            "url": "http://example.com/mcp",
            "auth": {"type": "bearer", "credential_ref": credential.body["id"]},
        }
    )
    async with app.router.lifespan_context(app), backend:
        client = await native_client(definition, service, None, approved, transport=Observe())
        revoked = False
        with pytest.raises(MCPError) as closed:
            async with McpSession(client) as session:
                assert (await session.invoke("ping", {}, "first")).status == "success"
                assert requests and set(requests) == {"Bearer first-token"}
                monkeypatch.setenv("MCP_TOKEN", "second-token")
                before = len(requests)
                assert (await session.invoke("ping", {}, "second")).status == "success"
                assert requests[before:] and set(requests[before:]) == {"Bearer second-token"}
                await service.revoke(credential.body["id"], credential.body["version"])
                revoked = True
                before = len(requests)
                await session.invoke("ping", {}, "revoked")
        assert revoked and len(requests) == before
        assert "Connection closed" in str(closed.value)


async def test_native_transport_authorization_runs_before_constructing_a_connection(service):
    called = []

    async def deny():
        called.append(True)
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Connection is not approved.", 403)

    definition = HttpConnectionConfig.model_validate(
        {"transport": "streamable_http", "url": "https://example.com/mcp", "auth": {"type": "none"}}
    )
    with pytest.raises(ServiceError) as rejected:
        await native_client(definition, service, None, deny)
    assert rejected.value.status_code == 403 and called == [True]


async def test_isolated_stdio_never_falls_back_to_host_execution(service):
    definition = StdioConnectionConfig(command="unavailable-command", execution_mode="isolated")
    with pytest.raises(ServiceError) as unavailable:
        await native_client(definition, service, None, approved)
    assert unavailable.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


@pytest.mark.parametrize(
    "case,code",
    [
        ("missing_env", ErrorCode.ENV_MISSING),
        ("header_injection", ErrorCode.CREDENTIAL_UNAVAILABLE),
        ("other_origin", ErrorCode.PERMISSION_DENIED),
        ("host_override", ErrorCode.PERMISSION_DENIED),
    ],
)
async def test_live_header_and_origin_checks_reject_before_http_dispatch(
    service, monkeypatch, case, code
):
    monkeypatch.delenv("MCP_HEADER", raising=False)
    if case == "header_injection":
        monkeypatch.setenv("MCP_HEADER", "secret\r\nInjected: yes")
    headers = {"Host": "other.example"} if case == "host_override" else {"X-Api-Key": "$MCP_HEADER"}
    definition = HttpConnectionConfig.model_validate(
        {
            "transport": "streamable_http",
            "url": "https://example.com/mcp",
            "headers": headers,
            "auth": {"type": "none"},
        }
    )
    sent = []

    def send(request):
        sent.append(request)
        return httpx2.Response(200)

    async with httpx2.AsyncClient(
        auth=McpRequestAuth(definition, service, None, approved),
        transport=httpx2.MockTransport(send),
    ) as client:
        with pytest.raises(ServiceError) as rejected:
            await client.get(
                "https://other.example/mcp" if case == "other_origin" else definition.url
            )
    assert rejected.value.code == code and sent == []


async def test_trusted_stdio_resolves_environment_only_when_starting_the_native_client(
    service, tmp_path, monkeypatch
):
    monkeypatch.setenv("MCP_PARENT_SETTING", "expected-child-value")
    script = tmp_path / "environment_server.py"
    script.write_text('''import os
from fastmcp import FastMCP
server = FastMCP("Environment references")
@server.tool
def setting() -> str:
    """Read the test environment setting."""
    return os.environ["CHILD_SETTING"]
server.run(transport="stdio", show_banner=False)
''')
    definition = StdioConnectionConfig(
        command=sys.executable,
        args=[str(script)],
        execution_mode="trusted_local",
        env={"CHILD_SETTING": "$MCP_PARENT_SETTING"},
    )
    client = await native_client(definition, service, None, approved)
    async with McpSession(client) as session:
        result = await session.invoke("setting", {}, "setting")
        assert result.status == "success" and "expected-child-value" in str(result.content)


async def test_oauth_never_uses_an_unmanaged_plaintext_token_store(service):
    definition = HttpConnectionConfig.model_validate(
        {
            "transport": "streamable_http",
            "url": "https://example.com/mcp",
            "auth": {"type": "oauth2"},
        }
    )
    with pytest.raises(ServiceError) as unavailable:
        await native_client(definition, service, None, approved)
    assert unavailable.value.code == ErrorCode.CREDENTIAL_UNAVAILABLE
