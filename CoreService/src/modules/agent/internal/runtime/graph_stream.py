"""Consume LangGraph's versioned modes, including nested workflow tasks and interrupts."""

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import AsyncExitStack
from typing import Any

from langchain_core.runnables import RunnableConfig, ensure_config
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import StreamMode

type EventConsumer = Callable[[dict[str, Any]], Awaitable[None]]


async def stream_graph(
    graph: CompiledStateGraph[Any, Any, Any, Any],
    graph_input: Any,
    config: RunnableConfig | None = None,
    *,
    consume: EventConsumer,
    context: Any = None,
    tasks: EventConsumer | None = None,
    **options: Any,
) -> Any:
    """Select only the root result. A nested graph must never replace its parent's state."""
    modes: list[StreamMode] = ["messages", "values"]
    if tasks is not None:
        modes.append("tasks")
    # A workflow invoked as a tool inherits its caller's checkpoint namespace.
    # Only this invocation's prefix is local. Descendants must retain their own paths.
    checkpoint_ns = ensure_config(config).get("configurable", {}).get("checkpoint_ns")
    prefix = tuple(checkpoint_ns.split("|")) if checkpoint_ns else ()
    output: Any = None
    sequence = 0
    parts = graph.astream(
        graph_input,
        config,
        context=context,
        stream_mode=modes,
        subgraphs=True,
        version="v2",
        **options,
    )
    async with AsyncExitStack() as resources:
        if isinstance(parts, AsyncGenerator):
            resources.push_async_callback(parts.aclose)
        async for part in parts:
            path = part["ns"]
            if path[: len(prefix)] != prefix:
                continue
            namespace = path[len(prefix) :]
            if part["type"] == "values":
                if not namespace:
                    output = part["data"]
                    if part.get("interrupts"):
                        output = {**output, "__interrupt__": part["interrupts"]}
                continue
            sequence += 1
            event = {
                "seq": sequence,
                "method": part["type"],
                "params": {"data": part["data"], "namespace": list(namespace)},
            }
            if part["type"] == "tasks" and tasks is not None:
                await tasks(event)
            elif part["type"] == "messages":
                await consume(event)
    return output
