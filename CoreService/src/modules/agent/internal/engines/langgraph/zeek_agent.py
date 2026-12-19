"""The complete, reusable LangGraph kernel shared by conversations and workflows."""

from typing import Any, NotRequired, TypedDict

from langchain_core.runnables import Runnable
from langgraph.config import get_config
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from zeekagent.domain.agents import AgentBinding
from zeekagent.modules.agent.internal.engines.langgraph.agent_execution import MainState
from zeekagent.modules.agent.internal.engines.langgraph.agent_runtime import (
    AgentRunContext,
    ZeekRuntime,
    admission_error,
)


class AgentRunInput(TypedDict):
    task: str
    run_id: str
    invocation_id: str
    generation: int
    config_digest: str


class AgentRunResult(TypedDict):
    status: str
    data: Any
    summary: str
    artifacts: list[str]
    verification: dict[str, Any]
    limitations: list[str]
    execution_ref: dict[str, Any]


class AgentState(MainState, AgentRunResult):
    task: NotRequired[str]


def create_zeek_agent(
    *,
    definition: AgentBinding | None,
    runtime: ZeekRuntime,
    checkpointer: Any = None,
    store: Any = None,
    name: str = "zeekagent",
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Compile without opening resources; every invocation requires its own live admission."""
    frozen = definition.model_copy(deep=True) if definition is not None else None
    builder = StateGraph(
        AgentState,
        input_schema=AgentRunInput,
        output_schema=AgentRunResult,
        context_schema=AgentRunContext,
    )

    def stage(node: str) -> Any:
        async def execute(state: dict[str, Any]) -> dict[str, Any]:
            execution = await runtime.resolve(frozen)
            if node == "context" and (
                state.get("run_id"),
                state.get("invocation_id"),
                state.get("generation"),
                state.get("config_digest"),
            ) != (
                execution.run.id,
                execution.invocation_id,
                execution.run.generation,
                execution.run.config_digest,
            ):
                raise admission_error()
            handler = execution.nodes.get(node)
            if handler is None:
                return {}
            if isinstance(handler, Runnable):
                result = await handler.ainvoke(state, get_config())
                if result.get("__interrupt__"):
                    from langgraph.errors import GraphInterrupt

                    raise GraphInterrupt(tuple(result["__interrupt__"]))
                return dict(result)
            return await handler(state)

        return execute

    for node in (
        "context",
        "intent",
        "prepare",
        "dispatch",
        "requested_task",
        "specialist_results",
        "agent",
        "task_boundary",
        "coordination_guidance",
        "executed",
        "verify",
        "prepare_response",
        "release_reply",
        "response",
        "conclude",
    ):
        builder.add_node(node, stage(node))

    async def dispatch(state: dict[str, Any]) -> list[Send] | str:
        execution = await runtime.resolve(frozen)
        return (
            [Send("requested_task", {"agent_id": target}) for target in execution.requested]
            if execution.requested
            else "agent"
        )

    builder.add_edge(START, "context")
    builder.add_edge("context", "intent")
    builder.add_edge("intent", "prepare")
    builder.add_edge("prepare", "dispatch")
    builder.add_conditional_edges("dispatch", dispatch, ["requested_task", "agent"])
    builder.add_edge("requested_task", "specialist_results")
    builder.add_edge("specialist_results", "agent")
    builder.add_edge("agent", "task_boundary")
    builder.add_conditional_edges(
        "task_boundary",
        lambda state: (
            "executed"
            if state.get("task_boundary_passed")
            else "coordination_guidance"
            if state.get("coordination_stalled")
            else "agent"
        ),
        ["executed", "coordination_guidance", "agent"],
    )
    builder.add_edge("coordination_guidance", "agent")
    builder.add_edge("executed", "verify")
    builder.add_conditional_edges(
        "verify",
        lambda state: (
            "agent"
            if state.get("verification_status") == "entry_incomplete"
            else "task_boundary"
            if state.get("verification_status") == "continuing"
            and state.get("task_boundary_passed") is False
            else "verify"
            if state.get("verification_status") == "continuing"
            else "prepare_response"
        ),
        ["verify", "prepare_response", "task_boundary", "agent"],
    )
    builder.add_conditional_edges(
        "prepare_response",
        lambda state: (
            "verify"
            if state.get("verification_status") == "continuing"
            else "response"
            if (
                state.get("verification_performed") and not state.get("verification_reply_reusable")
            )
            or state.get("zeek_replay_delivery")
            else "release_reply"
        ),
        ["response", "release_reply", "verify"],
    )
    builder.add_edge("release_reply", "conclude")
    builder.add_edge("response", "conclude")
    builder.add_edge("conclude", END)
    return builder.compile(checkpointer=checkpointer, store=store, name=name)
