"""Project typed Cohere V2 events into native LangChain message chunks."""

import importlib
from math import isfinite
from typing import Any


def whole_tokens(value: Any) -> int | None:
    if type(value) is int and value >= 0:
        return value
    if type(value) is float and isfinite(value) and value >= 0 and value.is_integer():
        return int(value)
    return None


class CohereProjection:
    def __init__(self) -> None:
        self.ended = False
        self.calls: dict[int, str] = {}
        self.active_calls: set[int] = set()
        self.messages = importlib.import_module("langchain_core.messages")

    def project(self, event: Any) -> Any:
        if self.ended:
            raise ValueError("The Cohere stream continued after its terminal event.")
        kind = event.type
        if kind == "message-start":
            return self.messages.AIMessageChunk(
                content="", response_metadata={"generation_id": event.id}
            )
        if kind == "content-delta":
            value = event.delta.message.content
            blocks = []
            if isinstance(getattr(value, "thinking", None), str):
                blocks.append(
                    {"type": "reasoning", "reasoning": value.thinking, "index": event.index}
                )
            if isinstance(getattr(value, "text", None), str):
                blocks.append({"type": "text", "text": value.text, "index": event.index})
            return self.messages.AIMessageChunk(content=blocks)
        if kind == "tool-plan-delta":
            value = event.delta.message.tool_plan
            return self.messages.AIMessageChunk(
                content=[{"type": "reasoning", "reasoning": value, "id": "cohere-tool-plan"}],
                additional_kwargs={"tool_plan": value},
            )
        if kind in {"tool-call-start", "tool-call-delta"}:
            call = event.delta.message.tool_calls
            index = event.index
            if type(index) is not int or index < 0:
                raise ValueError("The Cohere tool index is invalid.")
            if kind == "tool-call-start":
                if not isinstance(call.id, str) or not call.id or index in self.calls:
                    raise ValueError("The Cohere tool identity is missing or repeated.")
                self.calls[index] = call.id
                self.active_calls.add(index)
            elif index not in self.active_calls:
                raise ValueError("A Cohere tool delta has no preceding start event.")
            return self.messages.AIMessageChunk(
                content="",
                tool_call_chunks=[
                    {
                        "name": getattr(call.function, "name", None),
                        "args": getattr(call.function, "arguments", None),
                        "id": call.id if kind == "tool-call-start" else None,
                        "index": index,
                        "type": "tool_call_chunk",
                    }
                ],
            )
        if kind == "tool-call-end":
            if event.index not in self.active_calls:
                raise ValueError("A Cohere tool end has no active call.")
            self.active_calls.remove(event.index)
            return None
        if kind == "message-end":
            if self.active_calls:
                raise ValueError("The Cohere stream ended with unfinished tool calls.")
            if event.delta.error or event.delta.finish_reason == "ERROR":
                error = importlib.import_module("langchain_core.exceptions").ModelAPIError
                raise error("The Cohere stream reported a generation failure.")
            self.ended = True
            raw = event.delta.usage
            tokens = getattr(raw, "tokens", None)
            input_count = whole_tokens(getattr(tokens, "input_tokens", None))
            output_count = whole_tokens(getattr(tokens, "output_tokens", None))
            usage = None
            if input_count is not None and output_count is not None:
                usage = {
                    "input_tokens": input_count,
                    "output_tokens": output_count,
                    "total_tokens": input_count + output_count,
                }
            return self.messages.AIMessageChunk(
                content="",
                usage_metadata=usage,
                response_metadata={
                    "finish_reason": event.delta.finish_reason,
                    "raw_usage": raw.model_dump(mode="json") if raw is not None else None,
                },
                chunk_position="last",
            )
        if kind == "error":
            raise ValueError("The Cohere stream reported an error.")
        if kind.startswith("citation-"):
            return self.messages.AIMessageChunk(
                content="",
                additional_kwargs={
                    "cohere_citations": [event.model_dump(mode="json", exclude_none=True)]
                },
            )
        return None
