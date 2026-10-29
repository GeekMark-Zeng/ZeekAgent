"""Validate a frozen workflow closure against coordinated execution capabilities."""

from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflow_resources import WorkflowDependencies
from zeekagent.domain.workflows import AgentNode, McpToolNode, SubgraphNode, WorkflowDocument
from zeekagent.modules.execution.internal.runtime.collaboration_policy import (
    COORDINATION_TOOLS,
    READ_TOOLS,
    WRITE_TOOLS,
)

WORKFLOW_READ_TOOLS = READ_TOOLS - {"git_log", "report_agent_blocked", "publish_module_delivery"}


async def validate_workflow_capabilities(
    document: WorkflowDocument,
    dependencies: WorkflowDependencies,
    repository: Any,
    *,
    max_depth: int,
    max_items: int,
) -> bool:
    remaining = max_items
    has_agents = False

    async def visit(
        current: WorkflowDocument,
        bindings: WorkflowDependencies,
        path: tuple[str, ...],
        active: frozenset[str],
    ) -> None:
        nonlocal remaining, has_agents
        if len(path) >= max_depth:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The workflow exceeds its checked nesting depth.",
                409,
            )
        for name, node in current.nodes.items():
            remaining -= 1
            if remaining < 0:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "The workflow exceeds its checked node budget.",
                    413,
                )
            details: dict[str, Any] = {"node_id": name, "graph_path": list(path)}
            if isinstance(node, McpToolNode):
                details["required_capability"] = "controlled_external_effects"
            elif isinstance(node, AgentNode):
                has_agents = True
                allowed = WORKFLOW_READ_TOOLS | COORDINATION_TOOLS | {"ask_user"}
                if node.write_scope is not None:
                    allowed |= WRITE_TOOLS
                unsupported = sorted(set(node.tools) - allowed)
                if unsupported or bindings.agent_mcp.get(name):
                    details.update(
                        required_capability="scoped_workflow_agent", unsupported_tools=unsupported
                    )
                else:
                    continue
            elif isinstance(node, SubgraphNode):
                child = bindings.subgraphs.get(name)
                if child is None or child.id in active:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The frozen workflow closure is incomplete or cyclic.",
                        409,
                        details=details,
                    )
                version, child_bindings = await repository.get(child.workflow_id, child.id)
                if version.compiled_graph_digest != child.compiled_graph_digest:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "A frozen workflow dependency changed.",
                        409,
                        details=details,
                    )
                await visit(version.document, child_bindings, (*path, name), active | {child.id})
                continue
            else:
                continue
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "This workflow node cannot enforce the current task's execution boundary.",
                403,
                details=details,
            )

    await visit(document, dependencies, (), frozenset())
    return has_agents
