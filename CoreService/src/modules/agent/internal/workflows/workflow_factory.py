"""Compile real Agent/MCP adapters and explicit immutable subgraphs without opening models."""

import asyncio
from dataclasses import replace
from typing import Any

from langchain_core.runnables import Runnable, RunnableLambda

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflow_debug import Breakpoint
from zeekagent.domain.workflow_identity import dependency_digests
from zeekagent.domain.workflow_resources import WorkflowDependencies, WorkflowVersion
from zeekagent.domain.workflows import AgentNode, McpToolNode, Permission, WorkflowDocument
from zeekagent.modules.agent.internal.workflows.workflow_context import execution_context
from zeekagent.modules.agent.internal.workflows.workflow_kernel import (
    COMPILER_VERSION,
    CompiledWorkflow,
    compile_workflow,
)
from zeekagent.modules.execution.api.workflow_validation import validate_local
from zeekagent.modules.storage.api.workflow_versions import WorkflowVersionRepository


def limited_permission(
    current: Permission | None, inherited: Permission | None
) -> Permission | None:
    if inherited is None:
        return current
    return min(
        [current or "full", inherited], key=["workspace_readonly", "workspace_full", "full"].index
    )


class WorkflowGraphFactory:
    def __init__(
        self, repository: WorkflowVersionRepository, max_depth: int, max_items: int
    ) -> None:
        self.repository, self.max_depth, self.max_items = repository, max_depth, max_items

    async def build(
        self,
        document: WorkflowDocument,
        dependencies: WorkflowDependencies,
        version_id: str,
        *,
        checkpointer: Any = None,
        store: Any = None,
        interrupt_before: list[str] | None = None,
        interrupt_after: list[str] | None = None,
        breakpoints: list[Breakpoint] | None = None,
    ) -> CompiledWorkflow:
        document = document.model_copy(deep=True)
        dependencies = dependencies.model_copy(deep=True)
        registry: dict[str, tuple[WorkflowVersion, WorkflowDependencies]] = {}
        for child in dependencies.subgraphs.values():
            registry.update(
                await self.repository.closure(child, self.max_depth - 1, self.max_items)
            )
            if len(registry) > self.max_items:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "The workflow dependency closure is too large.",
                    413,
                )
        self.check_expanded_size(document, dependencies, registry)
        return await asyncio.to_thread(
            self._compile,
            document,
            dependencies,
            version_id,
            registry,
            None,
            checkpointer,
            store,
            interrupt_before,
            interrupt_after,
            breakpoints or [],
            [],
        )

    def check_expanded_size(
        self,
        document: WorkflowDocument,
        dependencies: WorkflowDependencies,
        registry: dict[str, tuple[WorkflowVersion, WorkflowDependencies]],
    ) -> None:
        costs: dict[str, int] = {}

        def count(current: WorkflowDocument, bindings: WorkflowDependencies) -> int:
            total = len(current.nodes)
            for child in bindings.subgraphs.values():
                if child.id not in costs:
                    version, child_bindings = registry[child.id]
                    costs[child.id] = count(version.document, child_bindings)
                total += costs[child.id]
                if total > self.max_items:
                    break
            if total > self.max_items:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "The expanded workflow exceeds its total node limit.",
                    413,
                    details={"limit_nodes": self.max_items},
                )
            return total

        count(document, dependencies)

    def _compile(
        self,
        document: WorkflowDocument,
        dependencies: WorkflowDependencies,
        version_id: str,
        registry: dict[str, tuple[WorkflowVersion, WorkflowDependencies]],
        inherited: Permission | None,
        checkpointer: Any = None,
        store: Any = None,
        before: list[str] | None = None,
        after: list[str] | None = None,
        breakpoints: list[Breakpoint] | None = None,
        path: list[str] | None = None,
    ) -> CompiledWorkflow:
        points = breakpoints or []
        path = path or []
        before = [
            *(before or []),
            *(
                point.node_id
                for point in points
                if point.graph_path == path and point.when == "before"
            ),
        ]
        after = [
            *(after or []),
            *(
                point.node_id
                for point in points
                if point.graph_path == path and point.when == "after"
            ),
        ]
        bindings = validate_local(document, self.max_depth, self.max_items)
        expected = {
            kind: {name for name, node in document.nodes.items() if node.type == kind}
            for kind in ("agent", "mcp_tool", "subgraph")
        }
        if (
            set(dependencies.agents) != expected["agent"]
            or set(dependencies.mcp) != expected["mcp_tool"]
            or set(dependencies.subgraphs) != expected["subgraph"]
            or not set(dependencies.models) <= expected["agent"]
            or not set(dependencies.fallbacks) <= set(dependencies.models)
            or not set(dependencies.agent_mcp) <= expected["agent"]
            or bool(dependencies.skills)
            and set(dependencies.skills) != expected["agent"]
            or dependency_digests(dependencies) != dependencies.digests
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The frozen workflow dependencies do not match its nodes.",
                409,
            )
        runnables: dict[str, Runnable[Any, Any]] = {}
        children: dict[str, CompiledWorkflow] = {}
        for name, node in document.nodes.items():
            cap = limited_permission(node.permission, inherited)
            if isinstance(node, (AgentNode, McpToolNode)):
                if isinstance(node, AgentNode) and "run_workflow" in node.tools:
                    raise ServiceError(
                        ErrorCode.INVALID_WORKFLOW,
                        "Use an explicit subgraph node for workflow composition.",
                        422,
                    )
                limited = node.model_copy(update={"permission": cap}, deep=True)
                runnables[name] = self.external(
                    version_id, name, limited, dependencies, bindings.outputs[name]
                )
            elif node.type == "subgraph":
                child = dependencies.subgraphs[name]
                if child.compiler_version != COMPILER_VERSION:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The subgraph requires an unavailable compiler version.",
                        409,
                    )
                stored, child_dependencies = registry[child.id]
                compiled = self._compile(
                    stored.document,
                    child_dependencies,
                    stored.id,
                    registry,
                    cap,
                    breakpoints=points,
                    path=[*path, name],
                )
                if compiled.compiled_graph_digest != stored.compiled_graph_digest:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The recompiled subgraph does not match its saved identity.",
                        409,
                    )
                runnables[name] = self.subgraph(compiled)
                children[name] = compiled
        kernel = compile_workflow(
            document,
            runnables,
            dependencies.digests,
            checkpointer=checkpointer,
            store=store,
            max_depth=self.max_depth,
            max_items=self.max_items,
            interrupt_before=before,
            interrupt_after=after,
        )
        return replace(kernel, children=children, version_id=version_id)

    @staticmethod
    def external(
        version_id: str,
        name: str,
        node: AgentNode | McpToolNode,
        dependencies: WorkflowDependencies,
        output_schema: dict[str, Any],
    ) -> Runnable[Any, Any]:
        if isinstance(node, AgentNode):
            from zeekagent.modules.agent.internal.engines.langgraph.agent_runtime import ZeekRuntime
            from zeekagent.modules.agent.internal.engines.langgraph.zeek_agent import (
                create_zeek_agent,
            )

            runtime = ZeekRuntime()
            component = create_zeek_agent(
                definition=dependencies.agents[name], runtime=runtime, name="zeekagent_" + name
            )

            async def agent(payload: dict[str, Any]) -> Any:
                return await execution_context().agent(
                    version_id,
                    name,
                    node,
                    dependencies,
                    payload,
                    output_schema,
                    component=component,
                    agent_runtime=runtime,
                )

            # RunnableLambda exposes its compiled dependency to native subgraph inspection.
            return RunnableLambda(agent)

        async def invoke(payload: dict[str, Any]) -> Any:
            context = execution_context()
            return await context.mcp(version_id, name, node, dependencies, payload, output_schema)

        return RunnableLambda(invoke)

    @staticmethod
    def subgraph(compiled: CompiledWorkflow) -> Runnable[Any, Any]:
        return (
            RunnableLambda(lambda payload: compiled.initial(payload["input"]))
            | compiled.graph
            | RunnableLambda(lambda state: state["workflow_output"])
        )
