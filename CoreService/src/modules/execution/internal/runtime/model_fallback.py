"""Reuse native fallback conversion while preserving service stop and permission errors."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    ModelFallbackMiddleware,
    ModelRequest,
    ModelResponse,
)
from langchain.agents.structured_output import AutoStrategy, ProviderStrategy, ToolStrategy
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.model_budgets import OutputBudgetPolicy
from zeekagent.domain.runs import RunConfiguration
from zeekagent.modules.capabilities.files.api.image_content import image_media_type
from zeekagent.modules.capabilities.models.api.models import (
    ModelFactory,
    model_retry_attempt,
    transient_model_error,
)
from zeekagent.modules.contracts.api.context_limits import is_context_overflow
from zeekagent.modules.execution.internal.runtime.output_budget import OutputBudgetMiddleware


class FallbackInputUnsupported(ServiceError):
    def __init__(self) -> None:
        super().__init__(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "This fallback model cannot accept the current input or requested tools.",
            503,
        )


def input_supported(request: ModelRequest[Any], image_types: list[str]) -> bool:
    profile = request.model.profile or {}
    if request.tools and profile.get("tool_calling") is not True:
        return False
    if (
        isinstance(request.response_format, ProviderStrategy)
        and profile.get("structured_output") is not True
    ):
        return False
    if (
        isinstance(request.response_format, ToolStrategy)
        and profile.get("tool_calling") is not True
    ):
        return False
    if (
        isinstance(request.response_format, AutoStrategy)
        and not (profile.get("structured_output") is True or profile.get("tool_calling") is True)
        and not (request.model.metadata or {}).get("zeek_capabilities")
    ):
        return False
    for message in request.messages:
        if isinstance(message.content, list):
            for block in message.content:
                if isinstance(block, dict) and block.get("type") in {
                    "image",
                    "image_url",
                    "input_image",
                }:
                    if profile.get("image_inputs") is not True or (
                        image_types and image_media_type(block) not in image_types
                    ):
                        return False
    return True


class SafeModelFallback(AgentMiddleware[AgentState[Any], Any]):
    def __init__(
        self,
        first: BaseChatModel,
        *additional: BaseChatModel,
        image_types: dict[int, list[str]] | None = None,
    ) -> None:
        self.native = ModelFallbackMiddleware(first, *additional)
        self.image_types = image_types or {}

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any] | AIMessage:
        blocked: Exception | None = None

        async def guarded(candidate: ModelRequest[Any]) -> ModelResponse[Any]:
            nonlocal blocked
            if blocked is not None:
                raise blocked
            if candidate.model is not request.model and not input_supported(
                candidate, self.image_types.get(id(candidate.model), [])
            ):
                raise FallbackInputUnsupported()
            try:
                return await handler(candidate)
            except Exception as error:
                if not transient_model_error(error) and not is_context_overflow(error):
                    blocked = error
                raise

        # Native middleware handles model substitution and cross-provider cache markers.
        # Once a service/permission error occurs, the guard performs no further I/O.
        return await self.native.awrap_model_call(request, guarded)


class LazyModelFallback(AgentMiddleware[AgentState[Any], Any]):
    def __init__(
        self,
        count: int,
        acquire: Callable[[int], Awaitable[BaseChatModel]],
        image_types: list[list[str]],
        recheck_selection: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.count, self.acquire, self.image_types = count, acquire, image_types
        self.recheck_selection = recheck_selection

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any] | AIMessage:
        scheduled = model_retry_attempt()
        if scheduled is not None:
            return await self._scheduled_call(request, handler, *scheduled)
        try:
            return await handler(request)
        except Exception as error:
            if not transient_model_error(error):
                raise
            primary_failure = error
        last_failure = primary_failure

        async def dispatch(candidate: ModelRequest[Any]) -> ModelResponse[Any]:
            if candidate.model is request.model:
                # Replay the observed failure to native conversion without repeating I/O.
                raise primary_failure
            return await handler(candidate)

        for index in range(1, self.count):
            try:
                model = await self.acquire(index)
                return await SafeModelFallback(
                    model, image_types={id(model): self.image_types[index]}
                ).awrap_model_call(request, dispatch)
            except Exception as error:
                if not (
                    transient_model_error(error)
                    or isinstance(error, FallbackInputUnsupported)
                    or is_context_overflow(error)
                ):
                    raise
                last_failure = error
        raise last_failure

    async def _scheduled_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
        retry_number: int,
        previous_error: Exception | None,
    ) -> ModelResponse[Any] | AIMessage:
        # Select one compatible candidate per external attempt. Native retry owns the total cap.
        if retry_number == 0:
            return await handler(request)
        if retry_number and self.recheck_selection is not None:
            await self.recheck_selection()
        preferred = min(retry_number, self.count - 1)
        last_failure = previous_error or FallbackInputUnsupported()

        async def dispatch(candidate: ModelRequest[Any]) -> ModelResponse[Any]:
            if candidate.model is request.model:
                # Native fallback conversion sees the prior failure without repeating its I/O.
                raise previous_error or last_failure
            return await handler(candidate)

        for index in [*range(preferred, self.count), *range(preferred)]:
            try:
                if index == 0:
                    return await handler(request)
                model = await self.acquire(index)
                return await SafeModelFallback(
                    model, image_types={id(model): self.image_types[index]}
                ).awrap_model_call(request, dispatch)
            except Exception as error:
                if not (isinstance(error, FallbackInputUnsupported) or is_context_overflow(error)):
                    raise
                last_failure = error
        raise last_failure


@asynccontextmanager
async def open_run_models(
    factory: ModelFactory,
    configuration: RunConfiguration,
    callbacks: list[BaseCallbackHandler],
    *,
    output_policy: OutputBudgetPolicy | None = None,
) -> AsyncIterator[tuple[BaseChatModel, list[AgentMiddleware[Any, Any, Any]]]]:
    assert configuration.model_binding is not None
    output_policy = output_policy or OutputBudgetPolicy()
    bindings = [configuration.model_binding, *configuration.fallback_bindings]
    async with AsyncExitStack() as stack:
        models: dict[int, BaseChatModel] = {}
        acquisition = asyncio.Lock()
        owner = next((getattr(callback, "invocation_id", None) for callback in callbacks), None)

        async def acquire(index: int) -> BaseChatModel:
            async with acquisition:
                if index not in models:
                    model = await stack.enter_async_context(
                        factory.open(bindings[index], callbacks=callbacks)
                    )
                    model.metadata = {
                        **(model.metadata or {}),
                        "zeek_output_purpose": output_policy.purpose,
                        **({"zeek_invocation_id": owner} if isinstance(owner, str) else {}),
                    }
                    models[index] = model
                return models[index]

        primary = await acquire(0)
        middleware: list[AgentMiddleware[Any, Any, Any]] = []
        if len(bindings) > 1:
            middleware.append(
                LazyModelFallback(
                    len(bindings),
                    acquire,
                    [binding.profile.image_media_types for binding in bindings],
                    recheck_selection=lambda: factory.authorize(bindings[0]),
                )
            )
        middleware.append(OutputBudgetMiddleware(bindings, output_policy))
        yield primary, middleware
