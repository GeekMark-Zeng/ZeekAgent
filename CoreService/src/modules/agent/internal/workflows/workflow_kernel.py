"""Compile validated workflows into native nodes, conditional edges, and reducer channels."""

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

from langchain_core.runnables import Runnable
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.workflows import WorkflowDocument
from zeekagent.modules.agent.internal.workflows.workflow_nodes import WorkflowNodes
from zeekagent.modules.agent.internal.workflows.workflow_reducers import (
    merge_disjoint,
    unique_reducer,
)
from zeekagent.modules.execution.api.workflow_flow import WorkflowFlow
from zeekagent.modules.execution.api.workflow_schemas import invalid, validate_value
from zeekagent.modules.execution.api.workflow_validation import validate_local

COMPILER_VERSION = "zeek.workflow.compiler/2"


@dataclass(frozen=True)
class CompiledWorkflow:
    graph: CompiledStateGraph[Any, Any, Any, Any]
    nodes: WorkflowNodes
    document_digest: str
    compiled_graph_digest: str
    node_names: dict[str, str]
    completion_names: dict[str, str]
    children: dict[str, "CompiledWorkflow"] = field(default_factory=dict)
    version_id: str | None = None

    def initial(self, value: dict[str, Any]) -> dict[str, Any]:
        validate_value(self.nodes.bindings.input, value, "/input")
        return {
            "workflow_input": deepcopy(value),
            "workflow_records": {},
            **{
                self.nodes.fields[key]: deepcopy(item)
                for key, item in self.nodes.bindings.document.initial_state.items()
            },
            **{channel: 0 for channel in self.nodes.counters.values()},
        }


def compile_workflow(
    document: WorkflowDocument,
    runnables: dict[str, Runnable[Any, Any]],
    resource_digests: dict[str, str],
    *,
    checkpointer: Any = None,
    store: Any = None,
    max_depth: int = 64,
    max_items: int = 100_000,
    interrupt_before: list[str] | None = None,
    interrupt_after: list[str] | None = None,
) -> CompiledWorkflow:
    document = document.model_copy(deep=True)
    bindings = validate_local(document, max_depth, max_items)
    external = {
        name
        for name, node in document.nodes.items()
        if node.type in {"agent", "mcp_tool", "subgraph"}
    }
    if set(runnables) != external or not external <= resource_digests.keys():
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "Every external workflow node requires a resolved runnable "
            "and immutable resource identity.",
            503,
        )
    names = sorted(document.nodes)
    fields = {
        name: "state_" + str(index)
        for index, name in enumerate(sorted(bindings.state.get("properties", {})))
    }
    outputs = {name: "output_" + str(index) for index, name in enumerate(names)}
    outcomes = {name: "outcome_" + str(index) for index, name in enumerate(names)}
    counters = {loop.id: "counter_" + str(index) for index, loop in enumerate(document.loops)}
    annotations: dict[str, Any] = {
        "run_id": str,
        "invocation_id": str,
        "generation": int,
        "config_digest": str,
        "workflow_edit_id": str,
        "workflow_input": dict[str, Any],
        "workflow_output": dict[str, Any],
        "workflow_records": Annotated[dict[str, Any], merge_disjoint],
        **{channel: Any for channel in [*outputs.values(), *outcomes.values()]},
        **{channel: int for channel in counters.values()},
    }
    for name, channel in fields.items():
        reducer = document.reducers.get(name)
        if reducer is None or reducer.kind == "replace":
            annotations[channel] = Any
        elif reducer.kind == "merge_disjoint":
            annotations[channel] = Annotated[dict[str, Any], merge_disjoint]
        else:
            annotations[channel] = Annotated[list[dict[str, Any]], unique_reducer(reducer.id_field)]
    state_type = TypedDict("WorkflowState", annotations, total=False)  # type: ignore[misc]
    graph = StateGraph(state_type)
    nodes = WorkflowNodes(bindings, fields, outputs, outcomes, counters, max_depth, max_items)
    flow = WorkflowFlow(document, max_items)
    used = set(names) | set(annotations)

    def host_name(label: str) -> str:
        name = "__zeek_" + label
        while name in used:
            name += "_"
        used.add(name)
        return name

    native_names = {
        name: host_name("node_" + str(index)) if ":" in name or "|" in name else name
        for index, name in enumerate(names)
    }
    complete = {name: host_name("complete_" + str(index)) for index, name in enumerate(names)}
    gates = {
        loop.entry: host_name("loop_" + str(index)) for index, loop in enumerate(document.loops)
    }
    signals = {
        edge: host_name("edge_" + str(index)) for index, edge in enumerate(sorted(flow.edges))
    }
    finish = host_name("finish")

    async def signal(state: dict[str, Any]) -> dict[str, Any]:
        return {}

    for name in names:
        graph.add_node(
            native_names[name],
            nodes.execute(name, runnables.get(name)),
            timeout=document.nodes[name].timeout_seconds,
            metadata={"workflow_node_id": name, "workflow_stage": "execute"},
        )
        graph.add_node(
            complete[name],
            nodes.complete(name),
            metadata={"workflow_node_id": name, "workflow_stage": "complete"},
        )
        graph.add_edge(native_names[name], complete[name])
    for loop in document.loops:
        graph.add_node(gates[loop.entry], nodes.gate(loop))
        graph.add_edge(gates[loop.entry], native_names[loop.entry])
    for identity in signals.values():
        graph.add_node(identity, signal)
    graph.add_node(finish, nodes.finish, defer=True)
    graph.add_edge(finish, END)

    def router(name: str) -> Any:
        outgoing = sorted(target for source, target in flow.edges if source == name)

        def route(state: dict[str, Any]) -> str | list[Send]:
            if state[outcomes[name]]["status"] == "retry":
                return native_names[name]
            targets = outgoing
            if document.nodes[name].type == "branch":
                selected = state[outputs[name]]["route"]
                if selected not in outgoing:
                    raise invalid("The branch output names an undeclared route.", "/nodes/" + name)
                targets = [selected]
            return [Send(signals[(name, target)], {}) for target in targets]

        return route

    for name in names:
        graph.add_conditional_edges(
            complete[name],
            router(name),
            [
                native_names[name],
                *[value for (source, _), value in signals.items() if source == name],
            ],
        )
        incoming = [signals[(source, name)] for source in sorted(flow.parents[name])]
        target = gates.get(name, native_names[name])
        if incoming and document.nodes[name].join == "all":
            graph.add_edge(incoming, target)
        else:
            for predecessor in incoming:
                graph.add_edge(predecessor, target)
    for source, target in flow.edges:
        if target == "END":
            graph.add_edge(signals[(source, target)], finish)
        elif (source, target) in flow.back_edges:
            graph.add_edge(signals[(source, target)], gates[target])
    graph.add_edge(START, gates.get(document.entry, native_names[document.entry]))
    before = interrupt_before or []
    after = interrupt_after or []
    if (set(before) | set(after)) - set(names):
        raise invalid("A breakpoint names an unknown workflow node.", "/breakpoints")
    compiled = graph.compile(
        checkpointer=checkpointer,
        store=store,
        interrupt_before=[native_names[name] for name in before],
        interrupt_after=[complete[name] for name in after],
        name=document.id,
    )
    document_digest = content_digest(document.model_dump(mode="json", by_alias=True))
    identity_value: dict[str, Any] = {
        "compiler_version": COMPILER_VERSION,
        "document_digest": document_digest,
        "resource_digests": resource_digests,
        "nodes": sorted(compiled.nodes),
        "edges": sorted([list(edge) for edge in flow.edges]),
    }
    identity = content_digest(identity_value)
    return CompiledWorkflow(compiled, nodes, document_digest, identity, native_names, complete)
