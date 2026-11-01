"""Native chat adapters with scoped transport, live credentials, and owned clients."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from functools import cached_property
from pathlib import Path
from typing import Any

import anthropic
import httpx2
from langchain.agents.middleware import ModelRetryMiddleware
from langchain_anthropic import ChatAnthropic
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, BaseCallbackHandler
from langchain_core.exceptions import ModelError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from langchain_openai import AzureChatOpenAI, ChatOpenAI
from pydantic import Field, SecretStr

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.model_budgets import OutputBudgetPolicy
from zeekagent.domain.provider_integrations import validate_integration_protocol
from zeekagent.domain.providers import ModelBinding
from zeekagent.modules.capabilities.models.internal.integrations.model_capabilities import (
    managed_model_metadata,
)
from zeekagent.modules.capabilities.models.internal.integrations.model_retry_activity import (
    AsyncRetryObserver,
    ObservedModelRetry,
    RetryObserver,
)
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)
from zeekagent.modules.capabilities.models.internal.integrations.provider_failures import (
    provider_failure_diagnostic,
)
from zeekagent.modules.contracts.api.credentials import CredentialReader, CredentialReadView
from zeekagent.modules.contracts.api.threads import joined_thread

ModelAuthorizer = Callable[[ModelBinding], Awaitable[None]]
_initial_anthropic_usage: ContextVar[dict[str, Any] | None] = ContextVar(
    "zeek_initial_anthropic_usage", default=None
)


class ManagedChatAnthropic(ChatAnthropic):
    """Isolate the pinned client's ownership hook; retain all native message conversion."""

    managed_sync_client: anthropic.Anthropic = Field(exclude=True, repr=False)
    managed_async_client: anthropic.AsyncAnthropic = Field(exclude=True, repr=False)

    @cached_property
    def _client(self) -> anthropic.Anthropic:
        return self.managed_sync_client

    @cached_property
    def _async_client(self) -> anthropic.AsyncAnthropic:
        return self.managed_async_client

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        token = _initial_anthropic_usage.set({})
        try:
            async for chunk in super()._astream(
                messages, stop=stop, run_manager=run_manager, **kwargs
            ):
                yield chunk
        finally:
            _initial_anthropic_usage.reset(token)

    def _make_message_chunk_from_anthropic_event(
        self,
        event: anthropic.types.RawMessageStreamEvent,
        *,
        stream_usage: bool = True,
        coerce_content_to_string: bool,
        block_start_event: anthropic.types.RawMessageStreamEvent | None = None,
    ) -> tuple[AIMessageChunk | None, anthropic.types.RawMessageStreamEvent | None]:
        initial = _initial_anthropic_usage.get()
        if event.type == "message_start" and initial is not None:
            initial.update(
                {
                    name: getattr(event.message.usage, name)
                    for name in event.message.usage.model_dump(exclude_none=True)
                }
            )
        if event.type == "message_delta" and initial:
            fallback = {
                name: initial[name]
                for name in (
                    "input_tokens",
                    "cache_read_input_tokens",
                    "cache_creation_input_tokens",
                    "cache_creation",
                )
                if getattr(event.usage, name, None) is None and name in initial
            }
            if fallback:
                event = event.model_copy(update={"usage": event.usage.model_copy(update=fallback)})
        return super()._make_message_chunk_from_anthropic_event(
            event,
            stream_usage=stream_usage,
            coerce_content_to_string=coerce_content_to_string,
            block_start_event=block_start_event,
        )


def transient_model_error(error: Exception) -> bool:
    cause: BaseException | None = error
    visited: set[int] = set()
    while cause is not None and id(cause) not in visited:
        visited.add(id(cause))
        if isinstance(cause, ServiceError):
            # A retryable local transaction is not permission to repeat model I/O.
            return False
        cause = cause.__cause__ or cause.__context__
    diagnostic = provider_failure_diagnostic(error)
    if diagnostic is not None:
        return diagnostic.code in {
            "model_timeout",
            "sdk_worker_timeout",
            "model_connection_failed",
            "sdk_worker_connection_failed",
            "model_rate_limited",
            "model_service_unavailable",
        }
    return isinstance(error, ModelError) and bool(error.is_retryable)


def model_retry_middleware(
    *,
    on_retry: RetryObserver | None = None,
    on_retry_async: AsyncRetryObserver | None = None,
) -> ModelRetryMiddleware:
    return ObservedModelRetry(
        on_retry,
        on_retry_async=on_retry_async,
        max_retries=5,
        retry_on=transient_model_error,
        on_failure="error",
        initial_delay=0,
        jitter=False,
    )


class ModelFactory:
    def __init__(
        self,
        credentials: CredentialReader,
        authorize: ModelAuthorizer,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        data_dir: Path | None = None,
    ) -> None:
        self.credentials = CredentialReadView(credentials.resolve)
        self.authorize = authorize
        self.transport = transport
        self.data_dir = data_dir

    @asynccontextmanager
    async def open(
        self,
        binding: ModelBinding,
        *,
        callbacks: list[BaseCallbackHandler] | None = None,
        timeout_seconds: float = 120,
    ) -> AsyncIterator[BaseChatModel]:
        validate_integration_protocol(
            binding.provider.integration_id,
            binding.provider.protocol,
            binding.provider.sdk_runtime_ref,
        )

        async def authorize() -> None:
            await self.authorize(binding)

        async with provider_clients(
            binding.provider,
            binding.workspace_id,
            self.credentials,
            authorize,
            transport=self.transport,
            timeout_seconds=timeout_seconds,
            model_name=binding.profile.name,
            data_dir=self.data_dir,
        ) as clients:
            common: dict[str, Any] = {
                "model": binding.profile.name,
                "api_key": SecretStr("zeek-managed-credential"),
                "base_url": binding.provider.base_url,
                "max_retries": 0,
                "timeout": timeout_seconds,
                "max_tokens": OutputBudgetPolicy().tokens(binding.profile),
                "streaming": True,
                "callbacks": callbacks,
                "metadata": {"zeek_model_ref": binding.model_ref},
                "cache": False,
                "output_version": "v1",
                # Explicit model declarations replace potentially stale integration defaults.
                "profile": {
                    "max_input_tokens": binding.profile.input_token_limit,
                    "max_output_tokens": binding.profile.max_output_tokens,
                    "text_inputs": True,
                    "text_outputs": True,
                    "image_inputs": binding.profile.vision,
                    "tool_calling": binding.profile.tool_calling,
                    "structured_output": binding.profile.structured_output,
                    "reasoning_output": binding.profile.reasoning,
                    **(
                        {"reasoning_effort_levels": binding.profile.reasoning_effort_levels}
                        if binding.profile.reasoning_effort_levels
                        else {}
                    ),
                },
            }
            if binding.profile.reasoning_effort is not None:
                common["reasoning_effort"] = binding.profile.reasoning_effort
            common["metadata"].update(managed_model_metadata(binding, common["profile"]))
            if binding.provider.sdk_runtime_ref is not None:
                from zeekagent.domain.errors import ErrorCode
                from zeekagent.modules.capabilities.models.internal.integrations.sdk_models import (
                    SDKChatModel,
                    SDKSession,
                )

                from .model_delegation import (
                    delegated_call,
                )
                from .sdk_environments import (
                    SDKEnvironments,
                )

                if self.data_dir is None or clients.http is None:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_UNAVAILABLE,
                        "SDK runtime storage and a managed HTTP client are required.",
                        503,
                    )
                session = SDKSession(
                    SDKEnvironments(self.data_dir),
                    binding,
                    clients.http,
                    timeout_seconds,
                    authorize,
                    delegate=lambda target, messages, options, budget: delegated_call(
                        self,
                        binding,
                        target,
                        messages,
                        options,
                        timeout_seconds,
                        output_budget_tokens=budget,
                    ),
                )
                try:
                    yield SDKChatModel(
                        session=session,
                        model_name=binding.profile.name,
                        profile=common["profile"],
                        callbacks=callbacks,
                        metadata=common["metadata"],
                        cache=False,
                    )
                finally:
                    await session.aclose()
                return

            def build_model() -> BaseChatModel:
                model: BaseChatModel
                if binding.provider.azure_openai is not None:
                    common.pop("base_url")
                    model = AzureChatOpenAI(
                        **common,
                        azure_endpoint=binding.provider.base_url,
                        azure_deployment=binding.profile.name,
                        api_version=binding.provider.azure_openai.api_version,
                        base_url=None,
                        azure_ad_token=None,
                        azure_ad_token_provider=None,
                        azure_ad_async_token_provider=None,
                        organization="",
                        disabled_params={},
                        client=clients.sync.chat.completions,
                        async_client=clients.async_.chat.completions,
                        root_client=clients.sync,
                        root_async_client=clients.async_,
                        use_responses_api=False,
                        stream_usage=True,
                    )
                elif binding.provider.protocol == "anthropic_messages":
                    model = ManagedChatAnthropic(
                        **common,
                        managed_sync_client=clients.sync,
                        managed_async_client=clients.async_,
                    )
                else:
                    model = ChatOpenAI(
                        **common,
                        client=clients.sync.chat.completions,
                        async_client=clients.async_.chat.completions,
                        root_client=clients.sync,
                        root_async_client=clients.async_,
                        use_responses_api=binding.provider.protocol == "openai_responses",
                        stream_usage=True,
                        use_previous_response_id=False,
                        store=False,
                    )
                return model

            model = await joined_thread(build_model)
            yield model
