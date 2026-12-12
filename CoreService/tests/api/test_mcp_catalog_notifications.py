"""Catalog notifications revoke prior tool approvals through public resource readback."""

import asyncio

from mcp.server.mcpserver import MCPServer
from mcp.server.subscriptions import InMemorySubscriptionBus, ToolsListChanged

from tests.api.test_approvals import decide
from tests.api.test_mcp_connections import connect, finish_connection, wait_review
from tests.api.test_mcp_connections import connections_api as connections_api
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_rounds import ManagedMcpClient


async def test_native_catalog_change_requires_new_digest_approval(connections_api, monkeypatch):
    app, client, resource, *_ = connections_api
    bus = InMemorySubscriptionBus()
    server = MCPServer("Changing catalog", subscriptions=bus)

    @server.tool()
    def ping() -> str:
        """Return a liveness response."""
        return "ready"

    async def native(*args, **kwargs):
        return ManagedMcpClient(server)

    monkeypatch.setattr(
        "zeekagent.modules.capabilities.mcp.internal.integrations.mcp_transports.native_client",
        native,
    )
    await connect(connections_api)
    await decide(client, await wait_review(connections_api))
    connection = await finish_connection(connections_api)
    tools = (await client.get(f"/api/v1/mcp-servers/{resource['id']}/tools")).json()["items"]
    old = tools[0]
    enabled = await client.patch(
        f"/api/v1/mcp-tools/{old['id']}",
        headers={"If-Match": f'"{old["version"]}"'},
        json={"enabled": True, "catalog_digest": old["catalog_digest"]},
    )
    assert enabled.status_code == 200, enabled.text

    @server.tool()
    def added() -> str:
        """Return an additional value."""
        return "new"

    await bus.publish(ToolsListChanged())
    async with asyncio.timeout(5):
        while True:
            tools = (await client.get(f"/api/v1/mcp-servers/{resource['id']}/tools")).json()[
                "items"
            ]
            current = next(item for item in tools if item["id"] == old["id"])
            if current["catalog_digest"] != old["catalog_digest"]:
                break
            await asyncio.sleep(0.01)
    assert len(tools) == 2
    assert not current["enabled"] and not current["catalog_approved"]
    rejected = await client.patch(
        f"/api/v1/mcp-tools/{old['id']}",
        headers={"If-Match": f'"{current["version"]}"'},
        json={"enabled": True, "catalog_digest": old["catalog_digest"]},
    )
    assert rejected.status_code == 409
    assert (await app.state.mcp_connections.get(connection.id)).version > connection.version
