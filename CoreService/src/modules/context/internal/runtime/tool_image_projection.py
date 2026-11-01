"""Share identical inline tool pixels within one request, never across durable history."""

import base64
import binascii
import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.context.internal.runtime.browser_history import completed_browser_outcome
from zeekagent.modules.context.internal.runtime.context_groups import native_groups

ImageIdentity = tuple[str, str, str | None]


def _identity(block: Any) -> ImageIdentity | None:
    if not isinstance(block, dict) or set(block) != {"type", "image_url"}:
        return None
    if block["type"] != "image_url":
        return None
    image = block["image_url"]
    if not isinstance(image, dict) or set(image) - {"url", "detail"}:
        return None
    url, detail = image.get("url"), image.get("detail")
    if detail is not None and not isinstance(detail, str):
        return None
    if not isinstance(url, str) or detail not in {None, "auto", "high", "low", "original"}:
        return None
    header, separator, encoded = url.partition(",")
    if not separator or not header.startswith("data:image/") or not header.endswith(";base64"):
        return None
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        return None
    return "sha256:" + hashlib.sha256(data).hexdigest(), header[5:-7], detail


def _eligible(messages: list[AnyMessage]) -> Iterator[tuple[int, ToolMessage]]:
    counts = Counter(
        call.get("id")
        for message in messages
        if isinstance(message, AIMessage)
        for call in [*message.tool_calls, *message.invalid_tool_calls]
    )
    offset = 0
    for group in native_groups(messages):
        start, offset = offset, offset + len(group)
        first = group[0]
        if not isinstance(first, AIMessage) or first.invalid_tool_calls:
            continue
        results = [item for item in group[1:] if isinstance(item, ToolMessage)]
        names = {call.get("id"): call["name"] for call in first.tool_calls}
        if (
            len(results) != len(first.tool_calls)
            or set(names) != {item.tool_call_id for item in results}
            or any(
                not isinstance(identifier, str) or counts[identifier] != 1 for identifier in names
            )
        ):
            continue
        for index, item in enumerate(group):
            if (
                not isinstance(item, ToolMessage)
                or item.status != "success"
                or not isinstance(item.content, list)
                or names.get(item.tool_call_id) not in {"run_browser", "read_artifact"}
            ):
                continue
            if names[item.tool_call_id] == "run_browser":
                try:
                    value = json.loads(item.text)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(value, dict) or not completed_browser_outcome(item, value):
                    continue
            yield start + index, item


def project_tool_images(messages: list[AnyMessage]) -> list[AnyMessage]:
    eligible = list(_eligible(messages))
    anchors: dict[ImageIdentity, tuple[str, int]] = {}
    identities: dict[tuple[int, int], ImageIdentity] = {}
    for index, message in eligible:
        for block_index, block in enumerate(message.content):
            identity = _identity(block)
            if identity is not None:
                identities[index, block_index] = identity
                anchors[identity] = message.tool_call_id, block_index
    projected = list(messages)
    for index, message in eligible:
        blocks = list(message.content)
        changed = False
        for block_index, block in enumerate(blocks):
            identity = identities.get((index, block_index))
            if identity is None or anchors[identity] == (message.tool_call_id, block_index):
                continue
            call_id, retained_index = anchors[identity]
            digest, media_type, detail = identity
            text = canonical_json(
                {
                    "retained_image_tool_call_id": call_id,
                    "retained_image_block_index": retained_index,
                    "digest": digest,
                    "media_type": media_type,
                    "detail": detail,
                    "notice": "Identical image bytes remain inline in the referenced tool result "
                    "in this request; not a new observation or a passing conclusion.",
                }
            )
            # Preserve tiny images when the reference would cost more than their payload.
            if len(canonical_json(block)) <= len(text) + 128:
                continue
            blocks[block_index] = {"type": "text", "text": text}
            changed = True
        if changed:
            projected[index] = message.model_copy(update={"content": blocks})
    return projected
