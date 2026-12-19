"""Preserve DeepSeek system text, multimodal tool results and continuation reasoning."""

import json
from typing import Any, cast


def managed_deepseek_class(model_class: Any) -> Any:
    class ManagedDeepSeek(model_class):  # type: ignore[misc]
        def _get_request_payload(self, input_: Any, *, stop: Any = None, **kwargs: Any) -> Any:
            payload = super()._get_request_payload(input_, stop=stop, **kwargs)
            original = self._convert_input(input_).to_messages()
            if len(original) != len(payload["messages"]):
                raise ValueError("Native message conversion changed the number of messages.")
            for source, target in zip(original, payload["messages"], strict=True):
                if (
                    source.type == "tool"
                    and isinstance(source.content, list)
                    and isinstance(target.get("content"), str)
                ):
                    # Older SDKs stringify tool arrays. Restore only their already converted
                    # image parts; never parse arbitrary text results or change message roles.
                    try:
                        blocks = json.loads(target["content"])
                    except ValueError:
                        blocks = None
                    if isinstance(blocks, list) and any(
                        isinstance(block, dict) and block.get("type") == "image_url"
                        for block in blocks
                    ):
                        target["content"] = blocks
                if source.type == "system" and isinstance(target["content"], list):
                    blocks = target["content"]
                    if not all(
                        isinstance(block, dict)
                        and block.get("type") == "text"
                        and isinstance(block.get("text"), str)
                        for block in blocks
                    ):
                        raise ValueError("DeepSeek system instructions support text only.")
                    target["content"] = "\n\n".join(block["text"] for block in blocks)
                if source.type != "ai":
                    continue
                reasoning = source.additional_kwargs.get("reasoning_content")
                if reasoning is None and isinstance(source.content, list):
                    parts = [
                        block.get("reasoning", block.get("thinking"))
                        for block in source.content
                        if isinstance(block, dict)
                        and block.get("type") in {"reasoning", "thinking"}
                    ]
                    if parts and all(isinstance(part, str) for part in parts):
                        reasoning = "".join(cast(list[str], parts))
                if isinstance(reasoning, str):
                    target["reasoning_content"] = reasoning
            return payload

    return ManagedDeepSeek
