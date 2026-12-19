"""Apply the frozen agent identity and current source's reductions at every dispatch boundary."""

from collections.abc import Awaitable, Callable, Collection
from copy import deepcopy
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from pydantic import ValidationError

from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_catalog import (
    AgentCatalog,
    resolve_reference,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_definitions import (
    resolve_definition,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.mcp_bindings import permits
from zeekagent.adapters.storage.api.agent_authority import AgentAuthority, read_agent_authority
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.config import AppSettings
from zeekagent.domain.agents import AgentBinding, AgentDefinition
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.task_execution import TaskExecutionBinding
from zeekagent.domain.tool_permissions import (
    AgentToolLimit,
    ToolPermissionSnapshot,
    narrower_permission,
)
from zeekagent.security.collaboration_policy import (
    check_collaboration_tool,
)


def active_definition(authority: AgentAuthority, source: AgentBinding) -> AgentDefinition:
    current = authority.agents.get(source.id)
    if (
        current is None
        or not current.enabled
        or current.source.scope != source.source.scope
        or current.source.scope_id != source.source.scope_id
    ):
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "An agent source is unavailable.", 403)
    definition = resolve_definition(current.definition)
    if definition.type != source.definition.type:
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "An agent source changed role.", 403)
    return definition


def templates(authority: AgentAuthority, definition: AgentDefinition) -> set[str]:
    candidates = list(authority.agents.values())
    return {
        item.id
        for ref in definition.delegation.template_refs
        if (item := resolve_reference(candidates, ref)) is not None
    }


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

        self.frozen = ToolPermissionSnapshot.model_validate(configuration.tool_permissions)
        self.ceilings = self.frozen.limits("frozen")

    async def current_limit(self, tool: str | None = None) -> AgentToolLimit | None:
        if tool is not None:
            check_collaboration_tool(self.configuration, tool)
        if self.configuration.task_binding is not None:
            result = await self.task_limit(tool)
        elif self.binding is not None:
            result = await self._agent_limit(self.binding)
        elif self.configuration.delegation_task_id is not None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "A task requires its frozen execution binding.", 403
            )
        else:
            return None

        result = self._apply_ceilings(result)
        if tool is not None and tool not in result.allowed_tools:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The selected agent does not allow this tool.", 403
            )
        return result

    async def parent_for_task(self, *, service_verification: bool) -> AgentToolLimit:
        """Separate admission of a required workflow check from model-visible delegation."""
        if self.binding is None or self.configuration.task_binding is not None:
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The parent cannot start tasks.", 403)
        authority = await self._agent_limit(self.binding, delegating=True)
        # The service may schedule the workflow's own read-only review without offering
        # start_agent_task to the node. Never grant that tool or skip an ancestor ceiling.
        required_check = service_verification and self.workflow_parent
        if "start_agent_task" not in authority.allowed_tools or not self.frozen.permits_task_start(
            service_verification=required_check
        ):
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The parent cannot start tasks.", 403)
        return self._apply_ceilings(authority)

    def _apply_ceilings(self, result: AgentToolLimit) -> AgentToolLimit:
        for ceiling in self.ceilings:
            result.permission = narrower_permission(result.permission, ceiling.permission)
            if ceiling.allowed_tools is not None:
                result.allowed_tools = [
                    name
                    for name in result.allowed_tools
                    if self._permitted(ceiling.allowed_tools, name)
                ]
        return result

    async def _authority(
        self,
        bindings: list[AgentBinding],
        *,
        resolve_templates: bool,
        task_id: str | None = None,
    ) -> AgentAuthority:
        if self.configuration.workspace_id != self.workspace_id or any(
            binding.source.scope_id not in (None, self.workspace_id) for binding in bindings
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The agent source is outside its workspace.", 403
            )
        scopes = {item.source.scope_id for item in bindings if item.source.scope != "builtin"}
        if resolve_templates:
            scopes.update((None, self.workspace_id))
        # File imports may publish new source versions. Finish them first, then check
        # every authority together without carrying a stale task across a refresh.
        for scope in dict.fromkeys((None, self.workspace_id)):
            if scope in scopes:
                await self.catalog.refresh(scope)
        return await read_agent_authority(
            self.database,
            self.workspace_id,
            agent_ids=None if resolve_templates else {source.id for source in bindings},
            task_id=task_id,
            development_id=self.configuration.development_id,
        )

    def _permitted(self, selectors: Collection[str], name: str) -> bool:
        tool = self.mcp_tools.get(name)
        return permits(selectors, tool) if tool is not None else name in selectors

    def _agent_tools(self, definition: AgentDefinition) -> set[str]:
        # Resolve selectors independently at each ceiling. Do not carry a wildcard
        # from one source past a narrower frozen or live tool selection.
        tools = {name for name in definition.tools if not name.startswith("mcp:")}
        if definition.type == "main" and (self.parent is None or self.workflow_parent):
            tools.update(
                item.id for item in self.mcp_tools.values() if permits(definition.tools, item)
            )
        else:
            tools.difference_update(self.mcp_tools)
        return tools

    async def _agent_limit(
        self, selected: AgentBinding, *, delegating: bool = False
    ) -> AgentToolLimit:
        chain = [selected, *([self.parent] if self.parent else []), *self.ancestors]
        try:
            authority = await self._authority(
                chain, resolve_templates=self.parent is not None and not self.workflow_parent
            )
        except ServiceError:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The selected agent source is unavailable.", 403
            ) from None
        current = active_definition(authority, selected)
        if delegating and not (
            selected.definition.delegation.enabled and current.delegation.enabled
        ):
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "Task delegation is not enabled.", 403)
        allowed = self._agent_tools(selected.definition) & self._agent_tools(current)
        permission = narrower_permission(selected.definition.permission, current.permission)
        if self.parent is not None:
            parent = active_definition(authority, self.parent)
            if not self.workflow_parent and (
                not parent.delegation.enabled or selected.id not in templates(authority, parent)
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The parent removed this delegate.", 403
                )
            for definition in (self.parent.definition, parent):
                permission = narrower_permission(permission, definition.permission)
                allowed &= self._agent_tools(definition)
        for ancestor in self.ancestors:
            for definition in (ancestor.definition, active_definition(authority, ancestor)):
                permission = narrower_permission(permission, definition.permission)
                allowed = {name for name in allowed if self._permitted(definition.tools, name)}
        ordered = dict.fromkeys([*current.tools, *self.mcp_tools])
        return AgentToolLimit(
            permission=permission, allowed_tools=[name for name in ordered if name in allowed]
        )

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
        if self.parent is None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "A task requires its original parent.", 403
            )
        chain = [self.parent, *self.ancestors]
        if binding.template is not None:
            chain.append(binding.template)
        authority = await self._authority(
            chain, resolve_templates=binding.template is not None, task_id=binding.task_id
        )
        task = authority.task
        if (
            task is None
            or task.id != binding.task_id
            or task.id != self.configuration.delegation_task_id
            or task.development_id != self.configuration.development_id
            or task.execution_epoch != self.configuration.delegation_epoch
            or task.execution_binding is None
            or task.execution_binding.get("digest") != binding.digest
            or binding.contract_digest != content_digest(task.contract.model_dump(mode="json"))
            or task.status not in {"running", "blocked"}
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
        permission = binding.permission
        for index, source in enumerate(chain):
            definition = active_definition(authority, source)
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
                if binding.template is not None and binding.template.id not in templates(
                    authority, definition
                ):
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "The parent removed this task template.", 403
                    )
            tools &= set(source.definition.tools) & set(definition.tools)
            permission = narrower_permission(permission, source.definition.permission)
            permission = narrower_permission(permission, definition.permission)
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
