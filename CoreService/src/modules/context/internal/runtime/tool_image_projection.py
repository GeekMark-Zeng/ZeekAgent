"""Project viewed screenshots as reversible references without rewriting source observations."""

import base64
import binascii
import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, ToolCall, ToolMessage

from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.context.internal.runtime.browser_history import completed_browser_outcome
from zeekagent.modules.context.internal.runtime.browser_image_history import index_browser_images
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


def _eligible(messages: list[AnyMessage]) -> Iterator[tuple[int, ToolMessage, ToolCall]]:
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
        calls = {call.get("id"): call for call in first.tool_calls}
        if (
            len(results) != len(first.tool_calls)
            or set(calls) != {item.tool_call_id for item in results}
            or any(
                not isinstance(identifier, str) or counts[identifier] != 1 for identifier in calls
            )
        ):
            continue
        for index, item in enumerate(group):
            if not isinstance(item, ToolMessage) or not isinstance(item.content, list):
                continue
            call = calls[item.tool_call_id]
            if item.name and item.name != call["name"]:
                continue
            if call["name"] == "run_browser":
                try:
                    value = json.loads(item.text)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(value, dict) or not completed_browser_outcome(item, value):
                    continue
            elif call["name"] != "read_artifact" or item.status != "success":
                continue
            yield start + index, item, call


def project_tool_images(
    messages: list[AnyMessage],
    *,
    image_readback: bool = False,
    readable_image_types: frozenset[str] | None = None,
) -> list[AnyMessage]:
    # A later native assistant response acknowledges the preceding tool batch.
    # A user message, service prompt, interrupted stream or retry is not an acknowledgment.
    observations = list(_eligible(messages))
    image_reads = {
        message.tool_call_id
        for _, message, call in observations
        if call["name"] == "read_artifact"
        and any(isinstance(b, dict) and b.get("type") == "image_url" for b in message.content)
    }
    boundary = (
        next(
            (
                i
                for i in reversed(range(len(messages)))
                if isinstance((reply := messages[i]), AIMessage)
                and not reply.invalid_tool_calls
                and not reply.additional_kwargs.get("zeek_runtime_context")
                and not reply.additional_kwargs.get("zeek_summary_artifact")
                and (reply.tool_calls or reply.text.strip())
                and not (
                    reply.tool_calls and all(c.get("id") in image_reads for c in reply.tool_calls)
                )
            ),
            -1,
        )
        if image_readback
        else -1
    )
    projected = list(messages)
    eligible = []
    for index, message, call in observations:
        artifact_id = call["args"].get("artifact_id")
        if index < boundary and (call["name"] == "run_browser" or isinstance(artifact_id, str)):
            indexed = index_browser_images(
                message,
                readable_media_types=readable_image_types,
                read_artifact_id=artifact_id if call["name"] == "read_artifact" else None,
            )
            if indexed is not message:
                projected[index] = indexed
                continue
        if message.status == "success":
            eligible.append((index, message))
    anchors: dict[ImageIdentity, tuple[str, int]] = {}
    identities: dict[tuple[int, int], ImageIdentity] = {}
    for index, message in eligible:
        for block_index, block in enumerate(message.content):
            identity = _identity(block)
            if identity is not None:
                identities[index, block_index] = identity
                anchors[identity] = message.tool_call_id, block_index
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
