"""Narrow content adaptations for audited SDK gaps, preserving native model execution."""

import importlib
import json
from typing import Any, Literal


def reasoning_message(message: Any, reasoning: str, index: str = "reasoning") -> Any:
    content = message.content
    blocks = (
        ([{"type": "text", "text": content}] if content else [])
        if isinstance(content, str)
        else content
    )
    return message.model_copy(
        update={
            "content": [
                {"type": "reasoning", "reasoning": reasoning, "index": index},
                *blocks,
            ]
        }
    )


def prepend_reasoning(result: Any, reasoning: str) -> Any:
    result.message = reasoning_message(result.message, reasoning)
    return result


def perplexity_public_output(message: Any) -> Any:
    steps = message.additional_kwargs.get("reasoning_steps")
    return (
        reasoning_message(
            message, json.dumps(steps, ensure_ascii=False, allow_nan=False), "reasoning_steps"
        )
        if steps
        else message
    )


def interfaze_public_output(message: Any) -> Any:
    """Project the native SDK's public side channel without manufacturing reasoning."""
    reasoning = message.additional_kwargs.get("reasoning")
    return (
        reasoning_message(message, reasoning)
        if isinstance(reasoning, str) and reasoning
        else message
    )


class FireworksReasoningClient:
    """Observe native SDK chunks without replacing their parsing or HTTP transport."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.reasoning: str | None = None

    async def create(self, **kwargs: Any) -> Any:
        stream = await self.client.create(**kwargs)
        if not kwargs.get("stream"):
            return stream

        async def observe() -> Any:
            try:
                async for chunk in stream:
                    value = chunk if isinstance(chunk, dict) else chunk.model_dump()
                    choices = value.get("choices") or []
                    delta = (choices[0].get("delta") or {}) if choices else {}
                    self.reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                    yield chunk
            finally:
                await stream.close()

        return observe()


class OpenAIReasoningClient:
    """Observe old OpenAI streams that use a context manager around native iteration."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.reasoning: str | None = None

    async def create(self, **kwargs: Any) -> Any:
        stream = await self.client.create(**kwargs)
        if not kwargs.get("stream"):
            return stream
        owner = self

        class ObservedStream:
            async def __aenter__(self) -> Any:
                await stream.__aenter__()
                return self

            async def __aexit__(self, *args: Any) -> Any:
                return await stream.__aexit__(*args)

            async def __aiter__(self) -> Any:
                async for chunk in stream:
                    value = chunk.model_dump()
                    choices = value.get("choices") or []
                    delta = (choices[0].get("delta") or {}) if choices else {}
                    owner.reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                    yield chunk

        return ObservedStream()


def fireworks_with_reasoning(model_class: Any) -> Any:
    class FireworksWithReasoning(model_class):  # type: ignore[misc]
        async def _astream(self, *args: Any, **kwargs: Any) -> Any:
            async for result in super()._astream(*args, **kwargs):
                reasoning = self.async_client.reasoning
                yield (
                    prepend_reasoning(result, reasoning)
                    if isinstance(reasoning, str) and reasoning
                    else result
                )

    return FireworksWithReasoning


def openai_delta_reasoning(model_class: Any) -> Any:
    """Preserve audited partner fields omitted by their OpenAI base converter."""

    class NativeWithReasoning(model_class):  # type: ignore[misc]
        def _convert_chunk_to_generation_chunk(
            self, chunk: dict[str, Any], default_chunk_class: Any, base_generation_info: Any
        ) -> Any:
            result = super()._convert_chunk_to_generation_chunk(
                chunk, default_chunk_class, base_generation_info
            )
            choices = chunk.get("choices") or []
            if result is not None and choices:
                delta = choices[0].get("delta") or {}
                reasoning = delta.get("reasoning") or delta.get("reasoning_content")
                if isinstance(reasoning, str) and reasoning:
                    result = prepend_reasoning(result, reasoning)
            return result

    return NativeWithReasoning


def dashscope_chat(model_class: Any) -> Any:
    """Keep the DashScope chat contract across the OpenAI client's parameter rewrites."""

    class DashScopeChat(model_class):  # type: ignore[misc]
        def _get_request_payload(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            payload: dict[str, Any] = super()._get_request_payload(*args, **kwargs)
            # Older DashScope models count reasoning differently for the two output fields.
            if "max_completion_tokens" in payload:
                payload["max_tokens"] = payload.pop("max_completion_tokens")
            if payload.get("tools"):
                if payload.get("tool_choice") in ("required", "any"):
                    payload["tool_choice"] = "auto"
                payload.setdefault("parallel_tool_calls", True)
            return payload

    return openai_delta_reasoning(DashScopeChat)


def openai_message_blocks(messages: list[Any], *, responses: bool = False) -> list[Any]:
    """Use LangChain's image conversion before applying the selected API's block labels."""
    convert = importlib.import_module("langchain_core.messages.utils").convert_to_openai_messages
    result = []
    for message in messages:
        # Native tool-turn converters use the message's call metadata and text preamble.
        # The image converter cannot consume LangChain v1 tool_call content blocks.
        tool_turn = message.type == "ai" and (message.tool_calls or message.invalid_tool_calls)
        if tool_turn or message.type == "tool" or not isinstance(message.content, list):
            result.append(message)
            continue
        content = convert(message, text_format="block", pass_through_unknown_blocks=False)[
            "content"
        ]
        if responses:
            blocks = []
            for block in content:
                if block["type"] == "text":
                    blocks.append({"type": "input_text", "text": block["text"]})
                elif block["type"] == "image_url":
                    image = block["image_url"]
                    blocks.append(
                        {
                            "type": "input_image",
                            "image_url": image["url"],
                            **({"detail": image["detail"]} if "detail" in image else {}),
                        }
                    )
                else:
                    raise ValueError("This Perplexity route supports text and image input only.")
            content = blocks
        result.append(message.model_copy(update={"content": content}))
    return result


def openai_transport_messages(
    messages: list[Any], *, text_format: Literal["block", "string"] = "block"
) -> list[Any]:
    """Project canonical input onto native wire formats without rewriting history."""
    convert = importlib.import_module("langchain_core.messages.utils").convert_to_openai_messages
    result = []
    for message in messages:
        if not isinstance(message.content, list):
            result.append(message)
            continue
        blocks = []
        call_ids = (
            {call["id"] for call in [*message.tool_calls, *message.invalid_tool_calls]}
            if message.type == "ai"
            else set()
        )
        for block in message.content:
            if isinstance(block, dict):
                if message.type == "ai" and block.get("type") == "reasoning":
                    continue
                if message.type == "ai" and block.get("type") == "tool_call":
                    if block.get("id") not in call_ids:
                        raise ValueError("A tool content block is missing its call metadata.")
                    continue
                if block.get("type") == "image" and "source_type" not in block:
                    if "base64" in block:
                        block = {**block, "source_type": "base64", "data": block["base64"]}
                    elif "url" in block:
                        block = {**block, "source_type": "url"}
            blocks.append(block)
        projected = message.model_copy(update={"content": blocks})
        content = convert(projected, text_format=text_format)["content"]
        result.append(message.model_copy(update={"content": content}))
    return result
