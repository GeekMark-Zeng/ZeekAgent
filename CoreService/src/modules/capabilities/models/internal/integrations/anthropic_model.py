"""Lazily loaded native Anthropic adapter with scoped clients and streaming usage."""

from collections.abc import AsyncIterator
from contextvars import ContextVar
from functools import cached_property
from typing import Any

import anthropic
from langchain_anthropic import ChatAnthropic
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun
from langchain_core.messages import AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk
from pydantic import Field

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
            # Empty string boundaries are normalized to text at index zero in v1.
            # Keep the provider's typed blocks so the first tool call owns that index.
            coerce_content_to_string=False,
            block_start_event=block_start_event,
        )
