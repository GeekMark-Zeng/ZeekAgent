"""Bounded control-flow proofs for declared workflow bindings, joins, and loops."""

from graphlib import TopologicalSorter
from itertools import product
from math import prod
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflows import WorkflowDocument
from zeekagent.modules.execution.internal.application.workflow_schemas import invalid, pointer_parts


def references(tree: dict[str, Any], path: str) -> list[tuple[str, str]]:
    result = []
    for key, value in tree.items():
        child = path + "/" + key.replace("~", "~0").replace("/", "~1")
        if set(value) == {"from"}:
            parts = pointer_parts(value["from"])
            if parts[0] == "nodes":
                result.append((parts[1], child))
        elif set(value) != {"value"}:
            result.extend(references(value, child))
    return result


class WorkflowFlow:
    """Validate after structural and binding checks, before any resource is executed."""

    def __init__(self, document: WorkflowDocument, max_items: int) -> None:
        self.document = document
        self.max_items = max_items
        self.edges = {(edge.from_, edge.to) for edge in document.edges}
        self.choices = {
            name: sorted({node.default_to, *(rule.to for rule in node.rules)})
            for name, node in document.nodes.items()
            if node.type == "branch"
        }
        self.edges.update(
            (name, target) for name, targets in self.choices.items() for target in targets
        )
        self.back_edges = {(loop.back_edge.from_, loop.back_edge.to) for loop in document.loops}
        self.forward = self.edges - self.back_edges
        self.parents: dict[str, set[str]] = {name: set() for name in document.nodes}
        self.children: dict[str, set[str]] = {name: set() for name in document.nodes}
        for source, target in self.forward:
            if target != "END":
                self.parents[target].add(source)
                self.children[source].add(target)
        self.order = list(TopologicalSorter(self.parents).static_order())
        self.node_refs = {
            name: references(
                {key: binding.model_dump(by_alias=True) for key, binding in node.bindings.items()},
                "/nodes/" + name + "/bindings",
            )
            + references(node.state_writes, "/nodes/" + name + "/state_writes")
            for name, node in document.nodes.items()
        }
        self.final_refs = references(
            {
                key: binding.model_dump(by_alias=True)
                for key, binding in document.output_bindings.items()
            },
            "/output_bindings",
        )

    def validate(self) -> None:
        if self.parents[self.document.entry]:
            raise invalid("The workflow entry cannot have forward predecessors.", "/entry")
        reachable = self.reachable(self.document.entry, self.children)
        if reachable != set(self.document.nodes):
            name = sorted(set(self.document.nodes) - reachable)[0]
            raise invalid("The node is unreachable from the workflow entry.", "/nodes/" + name)
        self.check_loops()
        count = prod(len(targets) for targets in self.choices.values())
        if count * (len(self.edges) + len(self.order) + 1) > self.max_items:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE,
                "Workflow control-flow proof exceeded the configured structure budget.",
                413,
            )
        for targets in product(*self.choices.values()):
            self.check_scenario(dict(zip(self.choices, targets, strict=True)))

    def check_scenario(self, choices: dict[str, str]) -> None:
        available: dict[str, set[str]] = {}
        for name in self.order:
            parents = {
                parent
                for parent in self.parents[name]
                if parent in available and (parent not in choices or choices[parent] == name)
            }
            if not parents and name != self.document.entry:
                continue
            node = self.document.nodes[name]
            if node.join == "all" and parents != self.parents[name]:
                raise invalid(
                    "join=all can wait for a predecessor excluded by a conditional route; "
                    "use join=any or restructure the graph.",
                    "/nodes/" + name + "/join",
                )
            histories = [available[parent] | {parent} for parent in sorted(parents)]
            completed = (
                (set.union(*histories) if node.join == "all" else set.intersection(*histories))
                if histories
                else set()
            )
            for producer, path in self.node_refs[name]:
                if producer not in completed:
                    raise invalid(
                        "The referenced node is not guaranteed to have completed "
                        "before this binding.",
                        path,
                    )
            available[name] = completed
        ends = {
            source
            for source, target in self.forward
            if target == "END"
            and source in available
            and (source not in choices or choices[source] == "END")
        }
        loops = {
            source
            for source, target in self.back_edges
            if source in available and (source not in choices or choices[source] == target)
        }
        if not ends and not loops:
            raise invalid("An execution path has no END or bounded loop continuation.", "/edges")
        if not loops:
            for producer, path in self.final_refs:
                if producer not in available:
                    raise invalid(
                        "A final output reads a node omitted by a conditional route.", path
                    )
        self.check_parallel_writes(available)

    def check_parallel_writes(self, available: dict[str, set[str]]) -> None:
        writers: dict[str, list[str]] = {}
        for name in available:
            for key in self.document.nodes[name].state_writes:
                reducer = self.document.reducers.get(key)
                if reducer is None or reducer.kind == "replace":
                    writers.setdefault(key, []).append(name)
        for key, names in writers.items():
            for index, left in enumerate(names):
                for right in names[index + 1 :]:
                    if left not in available[right] and right not in available[left]:
                        raise invalid(
                            "Potentially concurrent State writers require "
                            "a deterministic merge reducer.",
                            "/reducers/" + key,
                        )

    def check_loops(self) -> None:
        bodies = []
        for loop in self.document.loops:
            body = self.reachable(loop.entry, self.children) & self.reachable(
                loop.back_edge.from_, self.parents
            )
            for source, target in self.forward:
                if target in body and source not in body and target != loop.entry:
                    raise invalid(
                        "A loop body cannot be entered outside its declared entry.", "/loops"
                    )
            bodies.append((loop, body))
        for index, (left, left_body) in enumerate(bodies):
            for right, right_body in bodies[index + 1 :]:
                if left_body & right_body and not (
                    left_body < right_body or right_body < left_body
                ):
                    raise invalid("Loop bodies must be disjoint or strictly nested.", "/loops")
                if left.entry == right.entry:
                    raise invalid("Nested loops require distinct entry nodes.", "/loops")

    @staticmethod
    def reachable(start: str, edges: dict[str, set[str]]) -> set[str]:
        pending = [start]
        result: set[str] = set()
        while pending:
            name = pending.pop()
            if name not in result:
                result.add(name)
                pending.extend(edges[name])
        return result
