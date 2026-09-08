"""Expose a round hook through the native client's public session interface."""

from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any, cast

from fastmcp.client import Client
from mcp import ClientSession

RoundHook = Callable[
    [Callable[..., Awaitable[Any]], tuple[Any, ...], dict[str, Any]], Awaitable[Any]
]
round_hook: ContextVar[RoundHook | None] = ContextVar("mcp_round_hook", default=None)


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
