"""Translate LangChain v3 public tool blocks; provider protocol parsing stays in LangChain."""

from typing import Any, Literal

from zeekagent.adapters.storage.api.tool_streams import ToolCallFragment
from zeekagent.domain.serialization import canonical_json


def tool_fragment(payload: dict[str, Any], sequence: int) -> ToolCallFragment | None:
    event = payload.get("event")
    mode: Literal["snapshot", "append", "final"] = "snapshot"
    block = payload.get("content", {})
    if event == "content-block-delta":
        delta = payload.get("delta", {})
        if delta.get("type") == "block-delta":
            block = delta.get("fields", {})
        elif delta.get("type") == "legacy-block-delta":
            block = delta.get("fields", {}).get("tool_call_chunk", {})
            if block:
                block = {**block, "type": "tool_call_chunk"}
            mode = "append"
        else:
            return None
    elif event == "content-block-finish":
        mode = "final"
    elif event != "content-block-start":
        return None
    if not isinstance(block, dict) or block.get("type") not in {"tool_call", "tool_call_chunk"}:
        return None
    arguments = block.get("args", "")
    if event == "content-block-start":
        # Starts announce identity; their empty args object is a placeholder, not final input.
        text = ""
    elif isinstance(arguments, str):
        text = arguments
    else:
        text = canonical_json(arguments)
    return ToolCallFragment(
        event_key=f"v3:{sequence}",
        block_index=payload["index"],
        text=text,
        tool_call_id=block.get("id") or None,
        tool_name=block.get("name") or None,
        mode=mode,
    )
