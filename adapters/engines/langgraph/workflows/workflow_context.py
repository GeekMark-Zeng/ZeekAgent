"""Service-owned execution capabilities passed through native LangGraph runtime context."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from langgraph.runtime import get_runtime

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_invocation import (
    ObservedAgentInvocation,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.execution.api.model_scope import ModelCallScope
from zeekagent.adapters.engines.langgraph.workflows.workflow_agents import WorkflowAgentRunner
from zeekagent.adapters.engines.langgraph.workflows.workflow_mcp import WorkflowMcpRunner
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflow_resources import WorkflowDependencies
from zeekagent.domain.workflows import AgentNode, McpToolNode

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.driver import RunDriver


@dataclass
class WorkflowExecutionContext:
    driver: "RunDriver"
    parent: FileToolMiddleware
    scope: ModelCallScope
    authorize_version: Callable[[str], Awaitable[None]]
    capacity: asyncio.Semaphore
    agents: dict[str, ObservedAgentInvocation] = field(default_factory=dict)
    delegate_capacity: asyncio.Semaphore = field(init=False)

    def __post_init__(self) -> None:
        self.delegate_capacity = self.capacity

    async def agent(
        self,
        version_id: str,
        name: str,
        node: AgentNode,
        dependencies: WorkflowDependencies,
        payload: dict[str, Any],
        output_schema: dict[str, Any],
        *,
        component: Any = None,
        agent_runtime: Any = None,
    ) -> Any:
        async def authorize() -> None:
            await self.authorize_version(version_id)
            await self.parent.check_generation()

        model = dependencies.models.get(name) or self.parent.configuration.model_binding
        if model is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Select a main model for inherited workflow Agent nodes.",
                503,
            )
        runner = WorkflowAgentRunner(
            self.driver, self.parent, self.scope, authorize, self.capacity, output_schema
        )
        runner.child_capacity = self.delegate_capacity
        runner.component = component
        runner.agent_runtime = agent_runtime
        identifier = str(payload["invocation_id"])
        self.agents[identifier] = runner
        try:
            return await runner.execute_node(
                node,
                dependencies.agents[name],
                model,
                dependencies.agent_mcp.get(name, []),
                payload["input"],
                identifier,
                dependencies.fallbacks.get(name, []) if name in dependencies.models else None,
                dependencies.skills.get(name),
            )
        finally:
            # Invocation finalization already flushes its projections. Late native events
            # cannot reopen sealed model attempts, so completed runners need not accumulate.
            self.agents.pop(identifier, None)

    async def mcp(
        self,
        version_id: str,
        name: str,
        node: McpToolNode,
        dependencies: WorkflowDependencies,
        payload: dict[str, Any],
        output_schema: dict[str, Any],
    ) -> Any:
        if self.driver.mcp_connections is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The MCP connection manager is unavailable.", 503
            )

        async def authorize() -> None:
            await self.authorize_version(version_id)
            await self.parent.check_generation()

        runner = WorkflowMcpRunner(self.driver.mcp_connections, self.parent, authorize)
        return await runner.execute_node(
            node, dependencies.mcp[name], payload["input"], payload["invocation_id"], output_schema
        )

    async def consume(self, event: dict[str, Any]) -> None:
        for runner in tuple(self.agents.values()):
            await runner.consume(event)


def execution_context() -> WorkflowExecutionContext:
    context = get_runtime(WorkflowExecutionContext).context
    if not isinstance(context, WorkflowExecutionContext):
        raise ServiceError(
            ErrorCode.RUN_GENERATION_CONFLICT,
            "Workflow execution requires an active service-owned runtime context.",
            409,
        )
    return context
