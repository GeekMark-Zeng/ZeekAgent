"""A root-only execution window for reviewed verification commands after writers settle."""

from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )

verification_command: ContextVar[tuple[str, str] | None] = ContextVar(
    "verification_command", default=None
)


def owns_verification_window(tools: "FileToolMiddleware") -> bool:
    call = tools.active_call.get()
    return (
        tools.configuration.parent_agent_binding is None
        and call is not None
        and verification_command.get() == (tools.observer.invocation_id, call.logical_key)
    )
