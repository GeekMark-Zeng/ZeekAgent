"""Apply the frozen agent identity and current source's reductions at every dispatch boundary."""

from collections.abc import Awaitable, Callable
from copy import deepcopy
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from pydantic import ValidationError
from sqlalchemy import select

from zeekagent.config import AppSettings
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.agents import Agent
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.task_execution import TaskExecutionBinding
from zeekagent.domain.tool_permissions import AgentToolLimit
from zeekagent.modules.execution.internal.configuration.agent_catalog import (
    AgentCatalog,
    resolve_reference,
)
from zeekagent.modules.execution.internal.configuration.agent_definitions import resolve_definition
from zeekagent.modules.execution.internal.configuration.mcp_bindings import permits
from zeekagent.modules.execution.internal.runtime.collaboration_policy import (
    check_collaboration_tool,
)
from zeekagent.modules.storage.api.agent_task_tables import agent_tasks
from zeekagent.modules.storage.api.transactions import Database


class AgentPolicy:
    def __init__(
        self, database: Database, settings: AppSettings, configuration: RunConfiguration
    ) -> None:
        self.catalog = AgentCatalog(database, settings)
        self.database = database
        self.configuration = configuration
        self.binding = configuration.agent_binding
        self.parent = configuration.parent_agent_binding
        self.ancestors = configuration.ancestor_agent_bindings
        self.workflow_parent = configuration.workflow_parent
        self.workspace_id = configuration.workspace_id
        self.mcp_tools = {binding.tool.id: binding.tool for binding in configuration.mcp_tools}

    async def current_limit(self, tool: str | None = None) -> AgentToolLimit | None:
        if tool is not None:
            check_collaboration_tool(self.configuration, tool)
        if self.configuration.task_binding is not None:
            return await self.task_limit(tool)
        if self.binding is None:
            if self.configuration.delegation_task_id is not None:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "A task requires its frozen execution binding.",
                    403,
                )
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
        )
        if self.parent is not None:
            candidates = await self.catalog.available(self.workspace_id)
            parent = resolve_reference(candidates, self.parent.id)
            if parent is None or not parent.enabled:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The parent agent is unavailable.", 403
                )
            parent_definition = resolve_definition(parent.definition)
            parent_permission = self.parent.definition.permission
            if parent_definition.type != self.parent.definition.type:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The parent agent changed role.", 403
                )
            allowed = {
                value.id
                for ref in parent_definition.delegation.template_refs
                if (value := resolve_reference(candidates, ref)) is not None
            }
            if not self.workflow_parent and (
                self.binding.id not in allowed or not parent_definition.delegation.enabled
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

    async def task_limit(self, tool: str | None) -> AgentToolLimit:
        try:
            # Cache only the immutable parsed envelope, never a live authorization decision.
            payload = self.configuration.task_binding
            if getattr(self, "_task_payload", None) != payload or not hasattr(
                self, "_task_binding"
            ):
                self._task_binding = TaskExecutionBinding.model_validate(payload)
                self._task_payload = deepcopy(payload)
            binding = self._task_binding
        except ValidationError:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The task execution binding is invalid.", 403
            ) from None
        async with self.database.engine.connect() as connection:
            raw = await connection.scalar(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.id == binding.task_id,
                    agent_tasks.c.development_id == self.configuration.development_id,
                )
            )
        task = AgentTask.model_validate(raw) if raw is not None else None
        if (
            task is None
            or task.id != self.configuration.delegation_task_id
            or task.execution_epoch != self.configuration.delegation_epoch
            or task.execution_binding is None
            or task.execution_binding.get("digest") != binding.digest
            or binding.contract_digest != content_digest(task.contract.model_dump(mode="json"))
            or task.status not in {"running", "blocked"}
            or self.parent is None
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The task identity or frozen contract changed.", 403
            )
        if (
            self.parent != binding.parent
            or self.ancestors != binding.ancestors
            or self.configuration.parent_agent_binding != binding.parent
            or self.configuration.ancestor_agent_bindings != binding.ancestors
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The task's original permission ancestry changed.", 403
            )
        tools = set(binding.tools)
        levels = ["workspace_readonly", "workspace_full", "full"]
        permission = binding.permission
        refreshed = set()
        sources = {}
        for index, source in enumerate(
            [self.parent, *self.ancestors, *([binding.template] if binding.template else [])]
        ):
            if source.source.scope != "builtin" and source.source.scope_id not in refreshed:
                await self.catalog.refresh(source.source.scope_id)
                refreshed.add(source.source.scope_id)
            if source.id not in sources:
                sources[source.id] = Agent.model_validate(
                    (await self.catalog.row(source.id))["snapshot_json"]
                )
            current = sources[source.id]
            definition = resolve_definition(current.definition)
            if not current.enabled or definition.type != source.definition.type:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "A task permission source is unavailable.", 403
                )
            if index == 0:
                if (
                    not source.definition.delegation.enabled
                    or not definition.delegation.enabled
                    or "start_agent_task" not in source.definition.tools
                    or "start_agent_task" not in definition.tools
                ):
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "The parent disabled task delegation.", 403
                    )
                if binding.template is not None:
                    candidates = await self.catalog.available(self.workspace_id)
                    permitted = {
                        item.id
                        for ref in definition.delegation.template_refs
                        if (item := resolve_reference(candidates, ref)) is not None
                    }
                    if binding.template.id not in permitted:
                        raise ServiceError(
                            ErrorCode.PERMISSION_DENIED,
                            "The parent removed this task template.",
                            403,
                        )
            tools &= set(source.definition.tools) & set(definition.tools)
            permission = min(
                [permission, source.definition.permission, definition.permission], key=levels.index
            )
        if binding.purpose != "implementation":
            permission = "workspace_readonly"
        if tool is not None and tool not in tools:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The frozen task does not permit this tool.", 403
            )
        return AgentToolLimit(permission=permission, allowed_tools=sorted(tools))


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
