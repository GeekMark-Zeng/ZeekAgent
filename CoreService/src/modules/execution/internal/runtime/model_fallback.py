"""Reuse native fallback conversion while preserving service stop and permission errors."""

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
from zeekagent.modules.capabilities.models.api.models import ModelFactory, transient_model_error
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
                if not transient_model_error(error) and not (
                    candidate.model is not request.model and is_context_overflow(error)
                ):
                    blocked = error
                raise

        # Native middleware handles model substitution and cross-provider cache markers.
        # Once a service/permission error occurs, the guard performs no further I/O.
        return await self.native.awrap_model_call(request, guarded)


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
    async with AsyncExitStack() as stack:
        models = [
            await stack.enter_async_context(factory.open(binding, callbacks=callbacks))
            for binding in [configuration.model_binding, *configuration.fallback_bindings]
        ]
        owner = next((getattr(callback, "invocation_id", None) for callback in callbacks), None)
        if isinstance(owner, str):
            for model in models:
                model.metadata = {**(model.metadata or {}), "zeek_invocation_id": owner}
        for model in models:
            model.metadata = {
                **(model.metadata or {}),
                "zeek_output_purpose": output_policy.purpose,
            }
        middleware: list[AgentMiddleware[Any, Any, Any]] = []
        if len(models) > 1:
            middleware.append(
                SafeModelFallback(
                    *models[1:],
                    image_types={
                        id(model): binding.profile.image_media_types
                        for model, binding in zip(
                            models,
                            [configuration.model_binding, *configuration.fallback_bindings],
                            strict=True,
                        )
                    },
                )
            )
        middleware.append(
            OutputBudgetMiddleware(
                [configuration.model_binding, *configuration.fallback_bindings], output_policy
            )
        )
        yield models[0], middleware
