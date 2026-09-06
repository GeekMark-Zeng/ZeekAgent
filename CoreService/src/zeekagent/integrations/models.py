"""Native chat adapters with scoped transport, live credentials, and owned clients."""

import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from functools import cached_property
from typing import Any

import anthropic
import httpx2
import openai
from anyio import CancelScope
from langchain.agents.middleware import ModelRetryMiddleware
from langchain_anthropic import ChatAnthropic
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, BaseCallbackHandler
from langchain_core.exceptions import ModelError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from langchain_openai import ChatOpenAI
from pydantic import Field, SecretStr

from zeekagent.application.credentials import CredentialService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ModelBinding

ModelAuthorizer = Callable[[ModelBinding], Awaitable[None]]
_initial_anthropic_usage: ContextVar[dict[str, Any] | None] = ContextVar(
    "zeek_initial_anthropic_usage", default=None
)


class RejectSynchronousTransport(httpx2.BaseTransport):
    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "Model execution must use the managed asynchronous path.",
            503,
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
    return isinstance(error, ModelError) and bool(error.is_retryable)


def model_retry_middleware() -> ModelRetryMiddleware:
    return ModelRetryMiddleware(
        max_retries=3,
        retry_on=transient_model_error,
        on_failure="error",
        initial_delay=1,
        backoff_factor=2,
        max_delay=8,
    )


class ModelFactory:
    def __init__(
        self,
        credentials: CredentialService,
        authorize: ModelAuthorizer,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.credentials = credentials
        self.authorize = authorize
        self.transport = transport

    @asynccontextmanager
    async def open(
        self,
        binding: ModelBinding,
        *,
        callbacks: list[BaseCallbackHandler] | None = None,
        timeout_seconds: float = 120,
    ) -> AsyncIterator[BaseChatModel]:
        endpoint = httpx2.URL(binding.provider.base_url)
        ambient_names = (
            {
                line.partition(":")[0].strip()
                for line in os.environ.get("ANTHROPIC_CUSTOM_HEADERS", "").splitlines()
                if ":" in line
            }
            if binding.provider.protocol == "anthropic_messages"
            else set()
        )

        async def before_request(request: httpx2.Request) -> None:
            if (request.url.scheme, request.url.host, request.url.port) != (
                endpoint.scheme,
                endpoint.host,
                endpoint.port,
            ) or not request.url.path.startswith(endpoint.path.rstrip("/") + "/"):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The model request is outside its configured endpoint.",
                    403,
                )
            await self.authorize(binding)
            for name in ambient_names | {
                "Authorization",
                "X-Api-Key",
                "OpenAI-Organization",
                "OpenAI-Project",
            }:
                request.headers.pop(name, None)
            if binding.provider.credential_ref is not None:
                value = await self.credentials.resolve(
                    binding.provider.credential_ref,
                    kind="provider_api_key",
                    workspace_id=binding.workspace_id,
                )
                if not isinstance(value, str):
                    raise ServiceError(
                        ErrorCode.CREDENTIAL_UNAVAILABLE,
                        "This model requires a string API key credential.",
                        503,
                    )
                if binding.provider.protocol == "anthropic_messages":
                    request.headers["X-Api-Key"] = value
                else:
                    request.headers["Authorization"] = "Bearer " + value

        sync_http = httpx2.Client(
            follow_redirects=False,
            trust_env=False,
            timeout=timeout_seconds,
            transport=RejectSynchronousTransport(),
        )
        async_http = httpx2.AsyncClient(
            follow_redirects=False,
            trust_env=False,
            timeout=timeout_seconds,
            transport=self.transport,
            event_hooks={"request": [before_request]},
        )
        try:
            common: dict[str, Any] = {
                "model": binding.profile.name,
                "api_key": SecretStr("zeek-managed-credential"),
                "base_url": binding.provider.base_url,
                "max_retries": 0,
                "timeout": timeout_seconds,
                "max_tokens": binding.profile.max_output_tokens,
                "streaming": True,
                "callbacks": callbacks,
                "metadata": {"zeek_model_ref": binding.model_ref},
                "cache": False,
                "output_version": "v1",
                "profile": {
                    "max_input_tokens": binding.profile.max_input_tokens,
                    "max_output_tokens": binding.profile.max_output_tokens,
                    "text_inputs": True,
                    "text_outputs": True,
                    "image_inputs": binding.profile.vision,
                    "tool_calling": binding.profile.tool_calling,
                    "structured_output": binding.profile.structured_output,
                    "reasoning_output": binding.profile.reasoning,
                },
            }
            # Authentication is injected only immediately before an authorized HTTP send.
            # The SDK placeholder is never sent and cannot select ambient credentials.
            if binding.provider.protocol == "anthropic_messages":
                headers: dict[str, Any] = {name: anthropic.Omit() for name in ambient_names}
                headers.update({"Authorization": anthropic.Omit(), "X-Api-Key": anthropic.Omit()})
                sdk_args: dict[str, Any] = {
                    "api_key": "zeek-managed-credential",
                    "auth_token": "",
                    "webhook_key": "",
                    "base_url": binding.provider.base_url,
                    "default_headers": headers,
                    "max_retries": 0,
                    "timeout": timeout_seconds,
                }
                model: BaseChatModel = ManagedChatAnthropic(
                    **common,
                    managed_sync_client=anthropic.Anthropic(**sdk_args, http_client=sync_http),
                    managed_async_client=anthropic.AsyncAnthropic(
                        **sdk_args, http_client=async_http
                    ),
                )
            else:
                sdk_args = {
                    "api_key": "zeek-managed-credential",
                    "admin_api_key": "",
                    "organization": "",
                    "project": "",
                    "webhook_secret": "",
                    "base_url": binding.provider.base_url,
                    "default_headers": {
                        name: openai.Omit()
                        for name in (
                            "OpenAI-Organization",
                            "OpenAI-Project",
                        )
                    },
                    "max_retries": 0,
                    "timeout": timeout_seconds,
                }
                sync_sdk = openai.OpenAI(**sdk_args, http_client=sync_http)
                async_sdk = openai.AsyncOpenAI(**sdk_args, http_client=async_http)
                model = ChatOpenAI(
                    **common,
                    client=sync_sdk.chat.completions,
                    async_client=async_sdk.chat.completions,
                    root_client=sync_sdk,
                    root_async_client=async_sdk,
                    use_responses_api=binding.provider.protocol == "openai_responses",
                    stream_usage=True,
                    use_previous_response_id=False,
                    store=False,
                )
            yield model
        finally:
            with CancelScope(shield=True):
                sync_http.close()
                await async_http.aclose()
