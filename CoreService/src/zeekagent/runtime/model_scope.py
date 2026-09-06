"""Own in-flight model handlers through the native middleware extension point."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse

from zeekagent.domain.errors import ErrorCode, ServiceError


class ModelCallScope(AgentMiddleware[AgentState[Any], Any]):
    def __init__(self) -> None:
        self.tasks: set[asyncio.Task[ModelResponse[Any]]] = set()
        self.closed = False

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        if self.closed:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Model dispatch has been stopped.", 409
            )

        async def invoke() -> ModelResponse[Any]:
            return await handler(request)

        task = asyncio.create_task(invoke())
        self.tasks.add(task)
        try:
            return await task
        finally:
            self.tasks.discard(task)

    async def cancel(self) -> None:
        self.closed = True
        tasks = list(self.tasks)
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
