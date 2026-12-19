"""Own in-flight model handlers through the native middleware extension point."""

import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolMessage
from langgraph.types import Command

from zeekagent.domain.errors import ErrorCode, ServiceError


class ModelCallScope(AgentMiddleware[AgentState[Any], Any]):
    def __init__(self) -> None:
        self.tasks: set[asyncio.Task[Any]] = set()
        self.parents: dict[asyncio.Task[Any], asyncio.Task[Any] | None] = {}
        self.current: ContextVar[asyncio.Task[Any] | None] = ContextVar(
            "model_scope_owner", default=None
        )
        self.cancellation: asyncio.Task[None] | None = None
        self.closed = False
        self.models: set[asyncio.Task[Any]] = set()
        self.steered: set[asyncio.Task[Any]] = set()

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        return await self.invoke(lambda: handler(request), model=True)

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        return await self.invoke(lambda: handler(request))

    async def invoke[T](self, handler: Callable[[], Awaitable[T]], *, model: bool = False) -> T:
        if self.closed:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Execution dispatch has been stopped.", 409
            )

        async def invoke() -> T:
            token = self.current.set(asyncio.current_task())
            try:
                return await handler()
            finally:
                self.current.reset(token)

        task = asyncio.create_task(invoke())
        self.tasks.add(task)
        self.parents[task] = self.current.get()
        if model:
            self.models.add(task)
        try:
            return await task
        except asyncio.CancelledError:
            if task in self.steered and not self.closed:
                from zeekagent.adapters.engines.langgraph.execution.internal.runtime.policy import (
                    SteeringBoundary,
                )

                raise SteeringBoundary() from None
            raise
        finally:
            self.tasks.discard(task)
            self.models.discard(task)
            self.steered.discard(task)
            self.parents.pop(task, None)

    def steer_generation(self) -> bool:
        """Interrupt generation only; tool handlers retain their settlement boundary."""
        active = {task for task in self.tasks if not task.done()}
        if self.closed or not active or not active.issubset(self.models):
            return False
        changed = False
        for task in active:
            if task not in self.steered and self.parents.get(task) not in active:
                self.steered.add(task)
                task.cancel()
                changed = True
        return changed

    async def cancel(self) -> None:
        self.closed = True
        if self.cancellation is None:
            self.cancellation = asyncio.create_task(self._cancel())
        await asyncio.shield(self.cancellation)

    async def _cancel(self) -> None:
        tasks = list(self.tasks)
        for task in tasks:
            if not task.done() and self.parents.get(task) not in self.tasks:
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
