"""Native MCP tool-list notifications refresh owned catalogs without reconnecting."""

import asyncio

import pytest
from fastmcp import Context, FastMCP
from fastmcp.client import Client
from mcp.server.mcpserver import Context as SdkContext
from mcp.server.mcpserver import MCPServer
from mcp.server.subscriptions import InMemorySubscriptionBus, ToolsListChanged

from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_notifications import (
    CatalogNotifications,
)
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_session import McpSession


async def test_native_tool_list_notification_refreshes_catalog_on_same_connection():
    server = FastMCP("Dynamic catalog")
    changed = asyncio.Event()
    publications = []

    @server.tool
    async def expand(ctx: Context) -> str:
        """Publish an additional tool."""

        @server.tool
        def added(value: str) -> str:
            """Return the new value."""
            return value

        await ctx.session.send_tool_list_changed()
        return "expanded"

    async def publish(catalog):
        publications.append(catalog)
        changed.set()

    session = None
    client = Client(
        server,
        mode="legacy",
        message_handler=CatalogNotifications(lambda: session.notify_catalog_changed()),
    )
    session = McpSession(client, catalog_changed=publish)
    async with session:
        owner = session.owner
        assert {item["name"] for item in session.catalog()} == {"expand"}
        result = await session.invoke("expand", {}, "expand")
        assert result.status == "success"
        await asyncio.wait_for(changed.wait(), 5)
        assert {item["name"] for item in publications[-1]} == {"expand", "added"}
        assert "kept" in str((await session.invoke("added", {"value": "kept"}, "added")).content)
        assert session.owner is owner


async def test_unchanged_notifications_do_not_publish_or_revoke_catalog():
    server = FastMCP("Unchanged catalog")
    publications = []

    @server.tool
    async def notify(ctx: Context) -> str:
        """Send an unchanged tool-list notification."""
        await ctx.session.send_tool_list_changed()
        return "unchanged"

    async def publish(catalog):
        publications.append(catalog)

    session = None
    client = Client(
        server,
        mode="legacy",
        message_handler=CatalogNotifications(lambda: session.notify_catalog_changed()),
    )
    session = McpSession(client, catalog_changed=publish)
    async with session:
        digest = session.catalog_digest
        assert (await session.invoke("notify", {}, "one")).status == "success"
        assert (await session.invoke("notify", {}, "two")).status == "success"
        assert session.catalog_digest == digest
    assert publications == []


async def test_modern_subscription_refreshes_catalog_without_legacy_notifications():
    server = MCPServer("Modern dynamic catalog")
    changed = asyncio.Event()
    publications = []

    @server.tool()
    async def expand(ctx: SdkContext) -> str:
        """Expand the modern tool catalog."""

        @server.tool()
        def added() -> str:
            """Return a newly registered value."""
            return "modern"

        await ctx.notify_tools_changed()
        return "expanded"

    async def publish(catalog):
        publications.append(catalog)
        changed.set()

    async with McpSession(Client(server), catalog_changed=publish) as session:
        assert session.protocol_version == "2026-07-28"
        assert (await session.invoke("expand", {}, "expand")).status == "success"
        await asyncio.wait_for(changed.wait(), 5)
        assert {item["name"] for item in publications[-1]} == {"expand", "added"}
        assert "modern" in str((await session.invoke("added", {}, "added")).content)


async def test_catalog_change_rejects_queued_old_call_even_when_queue_is_full():
    server = FastMCP("Queued catalog change")
    started, change, delivered, release = (asyncio.Event() for _ in range(4))
    calls = []

    @server.tool
    def ping() -> str:
        """Count a tool dispatch."""
        calls.append("ping")
        return "ready"

    @server.tool
    async def expand(ctx: Context) -> str:
        """Wait while another call queues, then change the catalog."""
        started.set()
        await change.wait()

        @server.tool
        def added() -> str:
            """Return a new value."""
            return "new"

        await ctx.session.send_tool_list_changed()
        await release.wait()
        return "expanded"

    session = None

    def notified():
        session.notify_catalog_changed()
        delivered.set()

    session = McpSession(
        Client(server, mode="legacy", message_handler=CatalogNotifications(notified)), max_pending=1
    )
    async with session:
        active = asyncio.create_task(session.invoke("expand", {}, "expand"))
        await asyncio.wait_for(started.wait(), 5)
        queued = asyncio.create_task(session.invoke("ping", {}, "queued"))
        await asyncio.sleep(0)
        change.set()
        await asyncio.wait_for(delivered.wait(), 5)
        release.set()
        assert (await active).status == "success"
        with pytest.raises(ServiceError, match="catalog changed"):
            await asyncio.wait_for(queued, 5)
        assert calls == []


async def test_failed_catalog_publication_closes_connection_and_reports_loss():
    bus = InMemorySubscriptionBus()
    server = MCPServer("Publication failure", subscriptions=bus)
    lost = asyncio.Event()

    @server.tool()
    def ping() -> str:
        """Return a liveness reply."""
        return "ready"

    async def publish(catalog):
        raise RuntimeError("Catalog persistence unavailable")

    async def disconnected():
        lost.set()

    async with McpSession(
        Client(server), catalog_changed=publish, disconnected=disconnected
    ) as session:

        @server.tool()
        def added() -> str:
            """Return a new value."""
            return "new"

        await bus.publish(ToolsListChanged())
        await asyncio.wait_for(lost.wait(), 5)
        with pytest.raises(ServiceError, match="closed"):
            await session.invoke("ping", {}, "after-loss")
