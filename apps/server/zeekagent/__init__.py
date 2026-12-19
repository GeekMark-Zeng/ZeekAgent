"""ZeekAgent core service package."""

from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from langgraph.graph.state import CompiledStateGraph

    from zeekagent.adapters.engines.langgraph.agent.api.agent_runtime import ZeekRuntime
    from zeekagent.domain.agents import AgentBinding

__version__ = version("zeekagent-core")


def create_zeek_agent(
    *,
    definition: "AgentBinding | None",
    runtime: "ZeekRuntime",
    checkpointer: Any = None,
    store: Any = None,
    name: str = "zeekagent",
) -> "CompiledStateGraph[Any, Any, Any, Any]":
    """Create the complete native Agent graph without importing a separate Agent SDK."""
    from zeekagent.adapters.engines.langgraph.agent.api.zeek_agent import (
        create_zeek_agent as create,
    )

    return create(
        definition=definition, runtime=runtime, checkpointer=checkpointer, store=store, name=name
    )
