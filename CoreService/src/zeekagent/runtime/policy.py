"""Recheck model targets and runtime boundaries immediately before dispatch."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse

from zeekagent.application.execution import require_running
from zeekagent.application.runs import RunService
from zeekagent.config import AppSettings
from zeekagent.configuration.model_selection import ModelResolver
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ModelBinding
from zeekagent.persistence.transactions import Database


class SteeringBoundary(ServiceError):
    def __init__(self) -> None:
        super().__init__(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Pending guidance requires a new execution boundary.",
            409,
        )


class ModelTargetPolicy:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.resolver = ModelResolver(database, settings)

    async def authorize(self, binding: ModelBinding) -> None:
        if binding.provider_scope == "workspace":
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Workspace provider execution requires the resource activation service.",
                503,
            )
        current = await self.resolver.resolve(
            workspace_id=binding.workspace_id,
            turn_model=binding.model_ref,
            turn_model_present=True,
            session_model=None,
        )
        if (current.provider.protocol, current.provider.base_url, current.provider_scope) != (
            binding.provider.protocol,
            binding.provider.base_url,
            binding.provider_scope,
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The configured provider target changed after this run was accepted.",
                403,
            )


class ModelDispatchGate(AgentMiddleware[AgentState[Any], Any]):
    def __init__(
        self, runs: RunService, run_id: str, generation: int, capacity: asyncio.Semaphore
    ) -> None:
        self.runs = runs
        self.run_id = run_id
        self.generation = generation
        self.capacity = capacity

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        async with self.capacity:
            run = await self.runs.get(self.run_id)
            require_running(run, self.generation)
            if run.pending_input_ids:
                raise SteeringBoundary()
            return await handler(request)
