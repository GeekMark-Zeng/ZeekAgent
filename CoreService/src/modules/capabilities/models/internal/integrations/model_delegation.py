"""Delegate wrapper model calls only to frozen, independently authorized dependencies."""

from collections.abc import AsyncIterator
from typing import Any

from langchain_core.messages import AIMessageChunk, BaseMessage

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.model_capacity import output_parameter, requested_output_tokens
from zeekagent.domain.providers import ModelBinding, ModelProfile


async def delegated_call(
    factory: Any,
    binding: ModelBinding,
    target: str,
    messages: list[BaseMessage],
    options: dict[str, Any],
    timeout_seconds: float,
    *,
    request_output_tokens: int,
) -> AsyncIterator[AIMessageChunk]:
    child = binding.dependencies.get(target)
    if child is None:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The wrapper selected an unfrozen model target.", 403
        )
    await factory.authorize(binding)
    child = child.model_copy(deep=True)
    await factory.authorize(child)
    profile = child.profile.model_dump(mode="json")
    if binding.profile.reasoning_effort is not None:
        profile["reasoning_effort"] = binding.profile.reasoning_effort
    child.profile = ModelProfile.model_validate(profile)
    allowed = {"tools", "tool_choice", "parallel_tool_calls", "response_format", "stop", "strict"}
    if set(options) - allowed:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Wrapper options cannot change model configuration.", 422
        )
    options = dict(options)
    capacity = requested_output_tokens(binding.profile, {"max_tokens": request_output_tokens})
    requested_output_tokens(child.profile, {"max_tokens": capacity})
    options[output_parameter(child)] = capacity
    async with factory.open(child, callbacks=[], timeout_seconds=timeout_seconds) as model:
        if "tools" in options:
            model = model.bind_tools(options.pop("tools"), **options)
            options = {}
        first = True
        async for chunk in model.astream(messages, config={"callbacks": []}, **options):
            if first:
                chunk.response_metadata["zeek_actual_model_ref"] = child.model_ref
                first = False
            yield chunk
