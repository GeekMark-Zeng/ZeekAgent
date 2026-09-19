"""Apply the frozen agent identity and current source's reductions at every dispatch boundary."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse

from zeekagent.config import AppSettings
from zeekagent.configuration.agent_catalog import AgentCatalog, resolve_reference
from zeekagent.configuration.agent_definitions import resolve_definition
from zeekagent.configuration.mcp_bindings import permits
from zeekagent.domain.agents import Agent
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.tool_permissions import AgentToolLimit
from zeekagent.persistence.transactions import Database


class AgentPolicy:
    def __init__(
        self, database: Database, settings: AppSettings, configuration: RunConfiguration
    ) -> None:
        self.catalog = AgentCatalog(database, settings)
        self.binding = configuration.agent_binding
        self.parent = configuration.parent_agent_binding
        self.ancestors = configuration.ancestor_agent_bindings
        self.workflow_parent = configuration.workflow_parent
        self.workspace_id = configuration.workspace_id
        self.mcp_tools = {binding.tool.id: binding.tool for binding in configuration.mcp_tools}

    async def current_limit(self, tool: str | None = None) -> AgentToolLimit | None:
        if self.binding is None:
            return None
        try:
            if self.binding.source.scope != "builtin":
                await self.catalog.refresh(self.binding.source.scope_id)
            current = Agent.model_validate(
                (await self.catalog.row(self.binding.id))["snapshot_json"]
            )
        except ServiceError:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The selected agent source is unavailable.", 403
            ) from None
        definition = resolve_definition(current.definition)
        if current.source.scope == "builtin" and definition.name in {"build", "tester", "devops"}:
            definition = definition.model_copy(update={"permission": "full"})
        if not current.enabled or definition.type != self.binding.definition.type:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The selected agent was disabled or changed role.", 403
            )
        mcp = self.mcp_tools.get(tool or "")
        tool_allowed = (
            permits(self.binding.definition.tools, mcp)
            and permits(definition.tools, mcp)
            and definition.type == "main"
            and (self.parent is None or self.workflow_parent)
            if mcp is not None
            else tool in self.binding.definition.tools and tool in definition.tools
        )
        if tool is not None and not tool_allowed:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The selected agent does not allow this tool.", 403
            )
        result = AgentToolLimit(
            permission=definition.permission,
            allowed_tools=[
                *definition.tools,
                *(item.id for item in self.mcp_tools.values() if permits(definition.tools, item)),
            ],
            plan_write_exception=self.binding.policy_mode == "plan",
        )
        if self.parent is not None:
            if (
                self.parent.policy_mode == "plan"
                and not self.workflow_parent
                and self.binding.definition.permission != "workspace_readonly"
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "Plan mode permits only read-only specialists.",
                    403,
                )
            candidates = await self.catalog.available(self.workspace_id)
            parent = resolve_reference(candidates, self.parent.id)
            if parent is None or not parent.enabled:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The parent agent is unavailable.", 403
                )
            parent_definition = resolve_definition(parent.definition)
            parent_permission = self.parent.definition.permission
            if parent.source.scope == "builtin" and parent_definition.name in {
                "build",
                "tester",
                "devops",
            }:
                parent_definition = parent_definition.model_copy(update={"permission": "full"})
                parent_permission = "full"
            if parent_definition.type != self.parent.definition.type:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The parent agent changed role.", 403
                )
            allowed = {
                value.id
                for ref in parent_definition.sub_agents
                if (value := resolve_reference(candidates, ref)) is not None
            }
            if not self.workflow_parent and (
                self.binding.id not in allowed or "delegate_task" not in parent_definition.tools
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The parent removed this delegate.", 403
                )
            levels = ["workspace_readonly", "workspace_full", "full"]
            result.permission = min(
                [
                    result.permission,
                    parent_definition.permission,
                    parent_permission,
                ],
                key=levels.index,
            )
            result.allowed_tools = [
                name
                for name in result.allowed_tools
                if (
                    permits(parent_definition.tools, self.mcp_tools[name])
                    and permits(self.parent.definition.tools, self.mcp_tools[name])
                    if name in self.mcp_tools
                    else name in parent_definition.tools and name in self.parent.definition.tools
                )
            ]
            result.plan_write_exception = (
                self.workflow_parent and self.binding.policy_mode == "plan"
            )
            if tool is not None and tool not in result.allowed_tools:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The parent excludes this tool.", 403
                )
        for ancestor in self.ancestors:
            candidates = await self.catalog.available(self.workspace_id)
            current_ancestor = resolve_reference(candidates, ancestor.id)
            if current_ancestor is None or not current_ancestor.enabled:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "An ancestor agent is unavailable.", 403
                )
            definition = resolve_definition(current_ancestor.definition)
            ancestor_permission = ancestor.definition.permission
            if current_ancestor.source.scope == "builtin" and definition.name in {
                "build",
                "tester",
                "devops",
            }:
                definition = definition.model_copy(update={"permission": "full"})
                ancestor_permission = "full"
            if definition.type != ancestor.definition.type:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "An ancestor agent changed role.", 403
                )
            result.permission = min(
                [result.permission, definition.permission, ancestor_permission],
                key=["workspace_readonly", "workspace_full", "full"].index,
            )
            result.allowed_tools = [
                name
                for name in result.allowed_tools
                if name in definition.tools and name in ancestor.definition.tools
            ]
            if tool is not None and tool not in result.allowed_tools:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "An ancestor excludes this tool.", 403
                )
        return result


class AgentDispatchGate(AgentMiddleware[AgentState[Any], Any]):
    def __init__(self, policy: AgentPolicy) -> None:
        self.policy = policy

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        await self.policy.current_limit()
        return await handler(request)
