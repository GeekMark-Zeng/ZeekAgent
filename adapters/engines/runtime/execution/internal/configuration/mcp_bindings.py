"""Freeze approved MCP schemas and resolve explicit agent tool selectors."""

from collections.abc import Iterable

from sqlalchemy import select

from zeekagent.adapters.engines.runtime.execution.internal.configuration.mcp_catalog import (
    McpCatalog,
)
from zeekagent.adapters.storage.api.mcp_tables import mcp_tools
from zeekagent.domain.mcp import McpTool, McpToolBinding


def permits(selectors: Iterable[str] | None, tool: McpTool) -> bool:
    return selectors is None or bool(
        set(selectors) & {tool.id, tool.qualified_name, "mcp:*", f"mcp:{tool.server_id}/*"}
    )


async def freeze_tools(catalog: McpCatalog, workspace_id: str | None) -> list[McpToolBinding]:
    servers = {
        server.id: server for server in await catalog.available(workspace_id) if server.enabled
    }
    if not servers:
        return []
    async with catalog.database.engine.connect() as connection:
        values = await connection.scalars(
            select(mcp_tools.c.snapshot_json)
            .where(mcp_tools.c.server_id.in_(servers), mcp_tools.c.deleted.is_(False))
            .order_by(mcp_tools.c.id)
        )
        tools = [McpTool.model_validate(value) for value in values]
    return [
        McpToolBinding(tool=tool, server=servers[tool.server_id])
        for tool in tools
        if tool.enabled and tool.catalog_approved
    ]
