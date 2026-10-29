"""Check declared graph structure and State writes without inventing runtime dependencies."""

from graphlib import CycleError, TopologicalSorter
from typing import Any

from zeekagent.domain.workflows import SkipPolicy, WorkflowDocument
from zeekagent.modules.execution.internal.application.workflow_schemas import (
    SchemaProfile,
    invalid,
    pointer_parts,
    validate_value,
)
from zeekagent.modules.execution.internal.integrations.workflow_conditions import compile_condition


def validate_write_tree(tree: Any, path: str, *, root: bool = False) -> None:
    if not isinstance(tree, dict) or (not tree and not root):
        raise invalid("State writes require a field mapping with Binding leaves.", path)
    if not root and ("from" in tree or "value" in tree):
        if set(tree) == {"value"}:
            return
        if set(tree) == {"from"} and isinstance(tree["from"], str):
            try:
                parts = pointer_parts(tree["from"])
            except ValueError:
                raise invalid("Invalid State write JSON Pointer.", path) from None
            if parts[0] in {"input", "state", "nodes", "output"}:
                return
        raise invalid("State write leaves must have exactly one from or value member.", path)
    for key, value in tree.items():
        validate_write_tree(value, path + "/" + key)


def check_workflow_structure(document: WorkflowDocument, max_depth: int, max_items: int) -> None:
    profile = SchemaProfile(document.definitions, max_depth, max_items)
    state = profile.resolve(document.state_schema, "/state_schema")
    validate_value(state, document.initial_state, "/initial_state")
    profile.resolve(document.input_schema, "/input_schema")
    profile.resolve(document.output_schema, "/output_schema")
    edges: set[tuple[str, str]] = set()
    names = set(document.nodes)
    if document.entry not in names or names & {"START", "END", "__start__", "__end__"}:
        raise invalid("The workflow entry or a reserved node identifier is invalid.", "/entry")
    for edge in document.edges:
        pair = (edge.from_, edge.to)
        if pair in edges or edge.from_ not in names or edge.to not in names | {"END"}:
            raise invalid("Workflow edges must have unique, existing endpoints.", "/edges")
        if document.nodes[edge.from_].type == "branch":
            raise invalid(
                "Branch nodes use conditional routes instead of ordinary outgoing edges.", "/edges"
            )
        edges.add(pair)
    for name, node in document.nodes.items():
        base = "/nodes/" + name
        input_schema = profile.resolve(node.input_schema, base + "/input_schema")
        output = (
            profile.resolve(node.output_schema, base + "/output_schema")
            if node.output_schema is not None
            else {
                "type": "object",
                "properties": {"matched": {"type": "boolean"}, "route": {"type": "string"}},
                "required": ["matched", "route"],
                "additionalProperties": False,
            }
        )
        if isinstance(node.on_error, SkipPolicy):
            validate_value(
                output, node.on_error.replacement_output, base + "/on_error/replacement_output"
            )
        validate_write_tree(node.state_writes, base + "/state_writes", root=True)
        if node.type == "branch":
            for rule in node.rules:
                compile_condition(
                    rule.when,
                    {
                        "type": "object",
                        "properties": {"input": input_schema, "state": state},
                        "required": ["input", "state"],
                        "additionalProperties": False,
                    },
                    max_depth,
                    max_items,
                )
            for target in [node.default_to, *(rule.to for rule in node.rules)]:
                if target not in names | {"END"}:
                    raise invalid("A conditional route targets an unknown node.", base)
                edges.add((name, target))
    loop_ids: set[str] = set()
    counters: set[str] = set()
    back_edges: set[tuple[str, str]] = set()
    for loop in document.loops:
        pair = (loop.back_edge.from_, loop.back_edge.to)
        if (
            loop.id in loop_ids
            or loop.counter in counters
            or pair in back_edges
            or pair not in edges
            or loop.entry != loop.back_edge.to
        ):
            raise invalid(
                "Loop IDs, counters, and entry back edges must be unique and valid.",
                "/loops",
            )
        loop_ids.add(loop.id)
        counters.add(loop.counter)
        back_edges.add(pair)
    parents: dict[str, set[str]] = {name: set() for name in names}
    for source, target in edges - back_edges:
        if target != "END":
            parents[target].add(source)
    try:
        tuple(TopologicalSorter(parents).static_order())
    except CycleError:
        raise invalid("Workflow cycles must use declared bounded back edges.", "/loops") from None
    children: dict[str, set[str]] = {name: set() for name in names}
    for target, predecessors in parents.items():
        for source in predecessors:
            children[source].add(target)
    for loop in document.loops:
        pending = [loop.entry]
        reachable = set()
        while pending:
            node_id = pending.pop()
            if node_id not in reachable:
                reachable.add(node_id)
                pending.extend(children[node_id])
        if loop.back_edge.from_ not in reachable:
            raise invalid(
                "A registered back edge must close a forward path from its entry.", "/loops"
            )
    for name, predecessors in parents.items():
        if len(predecessors) > 1 and document.nodes[name].join is None:
            raise invalid(
                "A node with multiple forward predecessors must declare join=all or any.",
                "/nodes/" + name + "/join",
            )
    for key in document.reducers:
        if key not in state.get("properties", {}):
            raise invalid("A reducer must name a declared State field.", "/reducers/" + key)
    for name, node in document.nodes.items():
        if set(node.state_writes) & counters:
            raise invalid(
                "Node output cannot modify host-owned loop counters.",
                "/nodes/" + name + "/state_writes",
            )
