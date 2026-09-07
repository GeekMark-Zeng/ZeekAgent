"""Apply the frozen agent identity and current source's reductions at every dispatch boundary."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse

from zeekagent.config import AppSettings
from zeekagent.configuration.agent_catalog import AgentCatalog
from zeekagent.configuration.agent_definitions import resolve_definition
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
        if not current.enabled or definition.type != self.binding.definition.type:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The selected agent was disabled or changed role.", 403
            )
        if tool is not None and (
            tool not in self.binding.definition.tools or tool not in definition.tools
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The selected agent does not allow this tool.", 403
            )
        return AgentToolLimit(
            permission=definition.permission,
            allowed_tools=definition.tools,
            plan_write_exception=self.binding.policy_mode == "plan",
        )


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
