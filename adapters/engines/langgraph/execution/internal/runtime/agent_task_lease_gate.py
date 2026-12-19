"""Fence both model and tool dispatch from expired or replaced background workers."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolMessage
from langgraph.types import Command

from zeekagent.adapters.storage.api.agent_task_leases import (
    TaskLease,
    TaskLeaseStore,
    fenced_worker_error,
)
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunConfiguration


def configuration_lease(configuration: RunConfiguration) -> TaskLease | None:
    owner, token = configuration.delegation_worker_owner, configuration.delegation_worker_token
    if owner is None and token is None:
        if configuration.delegation_task_id is not None:
            raise fenced_worker_error()
        return None
    if not owner or token is None or not configuration.delegation_task_id:
        raise fenced_worker_error()
    return TaskLease(configuration.delegation_task_id, owner, token)


class TaskLeaseGate(AgentMiddleware[AgentState[Any], Any]):
    def __init__(self, database: Database, configuration: RunConfiguration) -> None:
        self.configuration = configuration
        self.store = TaskLeaseStore(database, configuration.delegation_worker_owner or "")

    async def check(self) -> None:
        configuration = self.configuration
        if configuration.delegation_worker_token is None:
            return
        if not await self.store.valid(
            configuration.delegation_task_id or "", configuration.delegation_worker_token
        ):
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT,
                "The background worker no longer holds the current task execution lease.",
                409,
                details={"recovery_required": True},
            )

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        await self.check()
        response = await handler(request)
        await self.check()
        return response

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        await self.check()
        response = await handler(request)
        await self.check()
        return response
