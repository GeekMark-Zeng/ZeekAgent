"""Forward native catalog notifications without blocking the protocol receiver."""

import asyncio
from collections.abc import Callable
from typing import Any

from fastmcp.client import Client
from fastmcp.client.messages import MessageHandler
from mcp.client.subscriptions import ToolsListChanged, listen
from mcp.types import ToolListChangedNotification


class CatalogNotifications(MessageHandler):
    def __init__(self, changed: Callable[[], None]) -> None:
        self.changed = changed

    async def on_tool_list_changed(self, message: ToolListChangedNotification) -> None:
        self.changed()


async def watch_catalog(
    client: Client[Any],
    changed: Callable[[], None],
    ready: asyncio.Future[None],
) -> None:
    try:
        async with listen(client.session, tools_list_changed=True) as subscription:
            if not subscription.honored.tools_list_changed:
                raise RuntimeError("The MCP server did not honor its tool-list subscription.")
            ready.set_result(None)
            async for event in subscription:
                if isinstance(event, ToolsListChanged):
                    changed()
    except BaseException as error:
        if not ready.done():
            ready.set_exception(error)
        raise
