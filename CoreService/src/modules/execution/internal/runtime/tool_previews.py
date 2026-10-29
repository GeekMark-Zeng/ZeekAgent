"""Project bounded text tool results while retaining a retrievable complete artifact."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from langchain_core.messages import AnyMessage, ToolMessage

from zeekagent.domain.serialization import content_digest


@dataclass(frozen=True)
class ToolPreview:
    message_id: str | None
    tool_call_id: str
    artifact_id: str
    original_chars: int
    retained_chars: int


async def project_tool_previews(
    messages: list[AnyMessage],
    *,
    max_chars: int,
    publish: Callable[[ToolMessage], Awaitable[str]],
) -> tuple[list[AnyMessage], list[ToolPreview]]:
    if max_chars < 1:
        raise ValueError("Tool previews require a positive character limit.")
    projected: list[AnyMessage] = []
    previews = []
    for message in messages:
        saved = message.additional_kwargs.get("zeek_tool_preview")
        valid = (
            isinstance(message, ToolMessage)
            and isinstance(message.content, str)
            and isinstance(saved, dict)
            and saved.get("projection_digest") == content_digest(message.content)
            and isinstance(saved.get("artifact_id"), str)
            and bool(saved["artifact_id"])
            and isinstance(saved.get("original_chars"), int)
            and isinstance(saved.get("retained_chars"), int)
            and saved["original_chars"] > saved["retained_chars"] > 0
        )
        if valid and isinstance(saved, dict) and isinstance(message, ToolMessage):
            if max_chars >= saved["retained_chars"]:
                projected.append(message)
                previews.append(
                    ToolPreview(
                        message.id,
                        message.tool_call_id,
                        saved["artifact_id"],
                        saved["original_chars"],
                        saved["retained_chars"],
                    )
                )
                continue
        if (
            not isinstance(message, ToolMessage)
            or not isinstance(message.content, str)
            or len(message.content) <= max_chars
        ):
            projected.append(message)
            continue
        artifact_id = (
            saved["artifact_id"] if valid and isinstance(saved, dict) else await publish(message)
        )
        if not artifact_id:
            raise ValueError("A complete tool result requires an actual artifact reference.")
        detail = ToolPreview(
            message.id,
            message.tool_call_id,
            artifact_id,
            saved["original_chars"] if valid and isinstance(saved, dict) else len(message.content),
            max_chars,
        )
        previews.append(detail)
        prefix = message.content[:max_chars]
        structured = False
        try:
            decoded = json.loads(message.content)
            structured = isinstance(decoded, (dict, list))
            if valid and isinstance(saved, dict) and saved.get("structured"):
                prefix = decoded["text"][:max_chars]
        except (ValueError, TypeError, KeyError, RecursionError):
            pass
        notice = (
            f"Tool output truncated: {max_chars} of {detail.original_chars} characters "
            f"retained. Read the complete output with read_artifact(artifact_id={artifact_id!r}) "
            "when available, or use the artifact content API."
        )
        content = (
            json.dumps(
                {"text": prefix, "artifact_id": artifact_id, "truncated": True, "notice": notice},
                ensure_ascii=False,
            )
            if structured
            else (prefix + "\n[" + notice + "]")
        )
        projected.append(
            message.model_copy(
                update={
                    "content": content,
                    "additional_kwargs": {
                        **message.additional_kwargs,
                        "zeek_tool_preview": {
                            "artifact_id": artifact_id,
                            "original_chars": detail.original_chars,
                            "retained_chars": max_chars,
                            "projection_digest": content_digest(content),
                            "structured": structured,
                        },
                    },
                }
            )
        )
    return projected, previews
