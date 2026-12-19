"""The per-call authorization hook is independent of the native transport."""

from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any

RoundHook = Callable[
    [Callable[..., Awaitable[Any]], tuple[Any, ...], dict[str, Any]], Awaitable[Any]
]
round_hook: ContextVar[RoundHook | None] = ContextVar("mcp_round_hook", default=None)
