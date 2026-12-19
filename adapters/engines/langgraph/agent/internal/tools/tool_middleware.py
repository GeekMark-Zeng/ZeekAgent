"""Replace a graph's file-tool scope while preserving context-only model support."""

from typing import Any

from langchain.agents.middleware import AgentMiddleware

from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
    FileContextMiddleware,
    FileToolMiddleware,
)
from zeekagent.adapters.engines.langgraph.sim_interface import SimInterface


def replace_tool_middleware(
    middleware: list[AgentMiddleware[Any, Any, Any]], tools: FileToolMiddleware | None
) -> list[AgentMiddleware[Any, Any, Any]]:
    return [
        tools
        if isinstance(item, FileToolMiddleware) and tools is not None
        else FileContextMiddleware(tools)
        if isinstance(item, FileContextMiddleware) and tools is not None
        else item
        for item in middleware
        # Verification coordination and collection each define their own fixed tool contract.
        if not isinstance(item, SimInterface)
    ]
