"""The container transport uses native MCP and closes owned duplex resources."""

import asyncio
import json

import pytest
from mcp.shared.exceptions import MCPError

from tests.integrations.mcp_container_engine import DuplexEngine
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.modules.capabilities.mcp.internal.integrations.container_mcp import (
    ContainerMcpChannel,
    ContainerMcpSpec,
    ContainerMcpTransport,
)
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_rounds import ManagedMcpClient
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_session import McpSession

SERVER = """
import os
from fastmcp import FastMCP
server = FastMCP("Container protocol test")
@server.tool()
def echo(text: str) -> str:
    return "x" * 10000 if text == "oversized" else os.environ["MCP_VALUE"] + ":" + text
server.run(transport="stdio", show_banner=False)
"""


@pytest.fixture
def transport(tmp_path):
    settings = SandboxSettings(enabled=True, image="sha256:" + "a" * 64, heartbeat_seconds=1)
    spec = ContainerMcpSpec(
        settings, tmp_path, tmp_path, tmp_path, "operation_test", "zeek-mcp-test"
    )
    engine = DuplexEngine()
    channel = ContainerMcpChannel(
        spec,
        ["/usr/local/bin/python", "-c", SERVER],
        {"MCP_VALUE": "explicit-env"},
        8192,
        connect=lambda _: engine,
    )
    permitted = [True]

    async def authorize():
        if not permitted[0]:
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The MCP connection was revoked.", 403)

    return ContainerMcpTransport(channel, authorize), engine, permitted


async def test_duplex_container_runs_a_native_mcp_tool_and_closes_all_resources(transport):
    target, engine, _ = transport
    actor = McpSession(ManagedMcpClient(target, timeout=10))
    try:
        await actor.start()
        assert [item["name"] for item in actor.catalog()] == ["echo"]
        result = await actor.invoke("echo", {"text": "hello"}, "call")
        assert "explicit-env:hello" in result.text
        options = engine.created[0].options
        assert options["stdin_open"] is True and options["network_mode"] == "none"
        assert options["log_config"]["type"] == "none"
        assert all(value["mode"] == "ro" for value in options["volumes"].values())
        request = json.loads(options["command"][0])
        assert request["environment"] == {"MCP_VALUE": "explicit-env"}
        assert request["timeout_seconds"] is None and request["stdio"] is True
    finally:
        await actor.close()
    assert engine.closed and engine.created[0].removed
    assert engine.created[0].process.poll() is not None


async def test_revocation_ends_an_idle_container_connection(transport):
    target, engine, permitted = transport
    actor = McpSession(ManagedMcpClient(target, timeout=10))
    try:
        await actor.start()
        permitted[0] = False
        for _ in range(300):
            if engine.created[0].removed:
                break
            await asyncio.sleep(0.01)
        assert engine.created[0].removed
        with pytest.raises((ServiceError, MCPError, RuntimeError)) as closed:
            await actor.invoke("echo", {"text": "denied"}, "call")
        assert "connect" in str(closed.value).lower() or "closed" in str(closed.value).lower()
    finally:
        await actor.close()
    assert engine.closed


async def test_oversized_container_reply_closes_the_transport(transport):
    target, engine, _ = transport
    actor = McpSession(ManagedMcpClient(target, timeout=10))
    try:
        await actor.start()
        with pytest.raises((ServiceError, MCPError)):
            await actor.invoke("echo", {"text": "oversized"}, "call")
    finally:
        await actor.close()
    assert engine.created[0].removed and engine.closed
