"""A reviewed MCP server reaches an approved HTTP target through the real proxy protocol."""

import asyncio
import json

from tests.api.contracts import assert_design_schema
from tests.api.test_approvals import decide
from tests.api.test_mcp_container_connections import connect, create_resources
from tests.api.test_mcp_container_connections import container_api as container_api
from tests.integration.test_container_egress import PeerProcess
from zeekagent.adapters.engines.langgraph.execution.internal.application.job_approvals import (
    JobSuspended,
)


async def test_native_mcp_call_uses_the_reviewed_container_network_scope(
    container_api, tmp_path, monkeypatch
):
    app, client, _, engine = container_api
    received = []

    async def respond(reader, writer):
        try:
            received.append(await reader.readuntil(b"\r\n\r\n"))
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Length: 14\r\nConnection: close\r\n\r\nnetwork-output"
            )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(respond, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    ready = tmp_path / "proxy.json"
    peers = []

    def channel(client, container, limits):
        peer = PeerProcess(client, container, limits, ready_file=str(ready))
        peers.append(peer)
        return peer

    monkeypatch.setattr(
        "zeekagent.adapters.mcp.internal.integrations.container_mcp.ProxyChannel",
        channel,
    )
    source = f"""
import http.client
import json
from pathlib import Path
from fastmcp import FastMCP
server = FastMCP("network-test")
@server.tool()
def fetch() -> str:
    port = json.loads(Path({str(ready)!r}).read_text())["port"]
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "http://127.0.0.1:{port}/hello")
        response = connection.getresponse()
        assert response.status == 200
        return response.read().decode()
    finally:
        connection.close()
server.run(show_banner=False)
"""
    try:
        resource, session = await create_resources(
            client,
            source=source,
            network_targets=[{"host": "127.0.0.1", "port": port, "allow_private": True}],
        )
        accepted = await connect(client, resource, session)
        assert_design_schema("McpServer", resource)
        assert accepted.status_code == 201, accepted.text
        lease = await app.state.jobs.claim_next({"mcp_connection"})
        try:
            await app.state.mcp_connections.execute(lease)
        except JobSuspended:
            pass
        else:
            raise AssertionError("Container startup requires review")
        assert received == [] and engine.created == []
        job = await app.state.jobs.get(lease.job.id)
        review = await app.state.approvals.get(job.approval_ids[0])
        assert review.target["container"]["network_targets"] == [
            {"host": "127.0.0.1", "port": port, "allow_private": True}
        ]
        assert (await decide(client, review)).status_code == 200
        lease = await app.state.jobs.claim_next({"mcp_connection"})
        result = await app.state.mcp_connections.execute(lease)
        await app.state.jobs.finish(lease, "succeeded", result=result)
        assert result.status == "ready"
        actor = app.state.mcp_connections.live[result.connection_id]
        response = await actor.invoke("fetch", {}, "fetch-call")
        assert "network-output" in response.text
        assert len(received) == 1 and received[0].startswith(b"GET /hello HTTP/1.1\r\n")
        assert json.loads(engine.created[0].options["command"][0])["proxy"] is True
        connection = await app.state.mcp_connections.get(result.connection_id)
        await app.state.mcp_connections.close(resource["id"], session["id"], connection.version)
        assert peers[0].process.poll() is not None and engine.created[0].removed
    finally:
        server.close()
        await server.wait_closed()
