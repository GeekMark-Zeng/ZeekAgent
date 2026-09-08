"""Project bounded text tool results while retaining a retrievable complete artifact."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from langchain_core.messages import AnyMessage, ToolMessage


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
        if (
            not isinstance(message, ToolMessage)
            or not isinstance(message.content, str)
            or len(message.content) <= max_chars
        ):
            projected.append(message)
            continue
        artifact_id = await publish(message)
        if not artifact_id:
            raise ValueError("A complete tool result requires an actual artifact reference.")
        detail = ToolPreview(
            message.id, message.tool_call_id, artifact_id, len(message.content), max_chars
        )
        previews.append(detail)
        projected.append(
            message.model_copy(
                update={
                    "content": message.content[:max_chars]
                    + f"\n[Tool output truncated: {max_chars} of "
                    f"{detail.original_chars} characters retained. "
                    f"Read the complete output with read_artifact(artifact_id={artifact_id!r}).]"
                }
            )
        )
    return projected, previews
