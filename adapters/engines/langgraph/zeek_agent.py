"""Bind durable stage names to the admitted harness and independent review decisions."""

from typing import Any, NotRequired, TypedDict

from langchain_core.runnables import Runnable
from langgraph.config import get_config
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from zeekagent.adapters.engines.langgraph.agent_execution import MainState
from zeekagent.adapters.engines.langgraph.agent_runtime import (
    AgentRunContext,
    ZeekRuntime,
    admission_error,
)
from zeekagent.domain.agents import AgentBinding
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.harnesses.minimal import loop as minimal
from zeekagent.harnesses.standard import loop as standard
from zeekagent.verification.transitions import after_authorization, after_review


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
    policy: HarnessPolicy | None = None,
    checkpointer: Any = None,
    store: Any = None,
    name: str = "zeekagent",
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Compile without opening resources; every invocation requires its own live admission."""
    frozen = definition.model_copy(deep=True) if definition is not None else None
    single = policy is not None and policy.single_agent
    development = minimal.DEVELOPMENT if single else standard.DEVELOPMENT
    builder = StateGraph(
        AgentState,
        input_schema=AgentRunInput,
        output_schema=AgentRunResult,
        context_schema=AgentRunContext,
    )

    def stage(node: str) -> Any:
        async def execute(state: dict[str, Any]) -> dict[str, Any]:
            execution = await runtime.resolve(frozen)
            if policy is not None and policy != execution.configuration.harness:
                raise admission_error()
            if single and node == "dispatch" and policy is not None:
                minimal.dispatch(policy, execution.requested)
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
        *dict.fromkeys(node for edge in development for node in edge if node != "dispatch"),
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
        policy = execution.configuration.harness
        targets = (
            minimal.dispatch(policy, execution.requested)
            if policy and policy.single_agent
            else standard.dispatch(execution.requested)
        )
        return [Send("requested_task", {"agent_id": target}) for target in targets] or "agent"

    builder.add_edge(START, "context")
    builder.add_edge("context", "intent")
    builder.add_edge("intent", "prepare")
    builder.add_edge("prepare", "dispatch")
    if not single:
        builder.add_conditional_edges("dispatch", dispatch, ["requested_task", "agent"])
    for source, target in development:
        builder.add_edge(source, target)
    builder.add_conditional_edges(
        "task_boundary",
        standard.after_development,
        ["executed", "coordination_guidance", "agent"],
    )
    builder.add_edge("coordination_guidance", "agent")
    builder.add_edge("executed", "verify")
    builder.add_conditional_edges(
        "verify",
        after_review,
        ["verify", "prepare_response", "task_boundary", "agent"],
    )
    builder.add_conditional_edges(
        "prepare_response",
        after_authorization,
        ["response", "release_reply", "verify"],
    )
    builder.add_edge("release_reply", "conclude")
    builder.add_edge("response", "conclude")
    builder.add_edge("conclude", END)
    return builder.compile(checkpointer=checkpointer, store=store, name=name)
