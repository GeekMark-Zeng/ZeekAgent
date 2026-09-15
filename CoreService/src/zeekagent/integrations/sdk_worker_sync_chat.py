"""Preserve standard chat chunks from audited synchronous vendor SDKs."""

import importlib
from typing import Any


class SyncChatProjection:
    def __init__(self) -> None:
        self.messages = importlib.import_module("langchain_core.messages")
        self.outputs = importlib.import_module("langchain_core.outputs")
        self.convert = importlib.import_module(
            "langchain_openai.chat_models.base"
        )._convert_delta_to_message_chunk
        self.usage: list[dict[str, Any]] = []
        self.identity: str | None = None
        self.has_response = False

    def failure(self) -> Exception:
        error = getattr(
            importlib.import_module("langchain_core.exceptions"), "ModelAPIError", RuntimeError
        )
        return error("The native stream failed or ended without a chat response.")

    def project(self, raw: dict[str, Any]) -> Any:
        if raw.get("error") is not None:
            raise self.failure()
        usage = raw.get("usage")
        if isinstance(usage, dict) and usage not in self.usage and len(self.usage) < 2:
            self.usage.append(usage)
        identity = raw.get("id")
        metadata = {}
        if isinstance(identity, str):
            if self.identity is None:
                self.identity = identity
                metadata["id"] = identity
            elif identity != self.identity:
                raise ValueError("The SDK stream identity changed during generation.")
        choices = raw.get("choices") or []
        self.has_response = self.has_response or bool(choices)
        delta = choices[0].get("delta", {}) if choices else {}
        message = self.convert(delta, self.messages.AIMessageChunk)
        reason = delta.get("reasoning_content") or delta.get("reasoning")
        if isinstance(reason, str) and reason:
            content = [{"type": "reasoning", "reasoning": reason}]
            content.extend(
                [{"type": "text", "text": message.content}]
                if isinstance(message.content, str) and message.content
                else message.content
                if isinstance(message.content, list)
                else []
            )
            message.content = content
        if choices and choices[0].get("finish_reason"):
            metadata["finish_reason"] = choices[0]["finish_reason"]
        message.response_metadata.update(metadata)
        return self.outputs.ChatGenerationChunk(message=message)

    def finish(self) -> Any:
        if not self.has_response:
            raise self.failure()
        usage = self.usage[0] if self.usage else {}
        fields = ("prompt_tokens", "completion_tokens", "total_tokens")
        complete = len(self.usage) == 1 and all(
            type(usage.get(key)) is int and usage[key] >= 0 for key in fields
        )
        complete = complete and usage["total_tokens"] == (
            usage["prompt_tokens"] + usage["completion_tokens"]
        )
        return self.outputs.ChatGenerationChunk(
            message=self.messages.AIMessageChunk(
                content="",
                usage_metadata={
                    "input_tokens": usage["prompt_tokens"],
                    "output_tokens": usage["completion_tokens"],
                    "total_tokens": usage["total_tokens"],
                }
                if complete
                else None,
                response_metadata={"raw_usage": self.usage},
            )
        )
