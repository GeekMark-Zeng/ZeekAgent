"""Expose a round hook through the native client's public session interface."""

from typing import Any, cast

from fastmcp.client import Client
from mcp import ClientSession

from zeekagent.modules.capabilities.mcp.api.mcp_rounds import round_hook


class SessionProxy:
    def __init__(self, session: ClientSession):
        self.session = session

    def __getattr__(self, name: str) -> Any:
        return getattr(self.session, name)

    async def call_tool(self, *args: Any, **kwargs: Any) -> Any:
        hook = round_hook.get()
        if hook is None:
            return await self.session.call_tool(*args, **kwargs)
        return await hook(self.session.call_tool, args, kwargs)


class ManagedMcpClient(Client[Any]):
    @property
    def session(self) -> ClientSession:
        return cast(ClientSession, SessionProxy(super().session))
