"""Shared tool-result projection for dispatch and read-only window measurement."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.context.internal.runtime.browser_history import (
    project_browser_history,
    project_browser_inputs,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.review_read_context import (
    read_pages,
    retained_read_pages,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.tool_image_projection import (
    project_tool_images,
)
from zeekagent.adapters.engines.langgraph.execution.api.tool_previews import (
    ToolPreview,
    project_tool_previews,
)
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import canonical_json, content_digest

MAX_INLINE_FILE_PAGE_CHARS = 8192


async def project_tool_messages(
    messages: list[AnyMessage],
    *,
    artifacts: ArtifactService,
    session_id: str,
    max_chars: int,
    publish: Callable[[ToolMessage], Awaitable[str]],
    file_page_fits: Callable[[list[AnyMessage]], bool],
    publish_input: Callable[[dict[str, Any]], Awaitable[str]] | None = None,
    receipt_readback: bool = False,
    stable_reads: bool = False,
    image_readback: bool = False,
    readable_image_types: frozenset[str] | None = None,
) -> tuple[list[AnyMessage], list[ToolPreview]]:
    async def restore(message: ToolMessage) -> ToolMessage:
        saved = message.additional_kwargs.get("zeek_tool_preview")
        if not (
            isinstance(saved, dict)
            and isinstance(saved.get("artifact_id"), str)
            and isinstance(message.content, str)
        ):
            return message
        artifact, data = await artifacts.content(saved["artifact_id"])
        content = data.decode("utf-8")
        if (
            artifact.origin.get("kind") != "context"
            or artifact.origin.get("purpose") != "tool_output"
            or artifact.origin.get("session_id") != session_id
            or saved.get("projection_digest") != content_digest(message.content)
            or saved.get("original_chars") != len(content)
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The saved tool preview cannot be restored in this scope.",
                409,
            )
        return message.model_copy(
            update={
                "content": content,
                "additional_kwargs": {
                    key: value
                    for key, value in message.additional_kwargs.items()
                    if key != "zeek_tool_preview"
                },
            }
        )

    projected: list[AnyMessage] = []
    capacity_view = list(messages)
    previews = []
    calls: dict[str, str] = {}
    for index, message in enumerate(messages):
        if isinstance(message, AIMessage):
            calls = {
                identifier: item["name"]
                for item in message.tool_calls
                if isinstance(identifier := item.get("id"), str)
            }
        file_page = (
            isinstance(message, ToolMessage)
            and calls.get(message.tool_call_id) == "read_file"
            and isinstance(message.content, str)
        )
        if file_page and isinstance(message, ToolMessage):
            complete = await restore(message)
            assert isinstance(complete.content, str)
            candidate = [*capacity_view[:index], complete, *capacity_view[index + 1 :]]
            # Native reads already page by lines and bytes. Preserve that page when
            # the frozen model can accept it; small/unknown models retain previews.
            if len(complete.content) <= MAX_INLINE_FILE_PAGE_CHARS or file_page_fits(candidate):
                capacity_view = candidate
                projected.append(complete)
                continue
        if isinstance(message, ToolMessage) and (
            calls.get(message.tool_call_id)
            in {
                "web_fetch",
                "web_search",
                "read_artifact",
                "run_shell",
                "run_validation",
                "run_browser",
                "get_process",
            }
        ):
            # These tools already own bounded previews or explicit paging semantics.
            projected.append(await restore(message))
            continue
        values, details = await project_tool_previews(
            [message], max_chars=max_chars, publish=publish
        )
        projected.extend(values)
        previews.extend(details)
    pages = read_pages(projected)
    retained = retained_read_pages(pages, stable=stable_reads)
    latest = {page.source: page for page in pages}
    for page in reversed(pages):
        anchor = retained[page.index]
        current = latest[page.source]
        newer = None
        # Never call a superseded intermediate version current. Only the newest
        # file version may displace earlier pages, and its anchor must stay visible.
        if not page.artifact and current.digest != page.digest:
            target = retained[current.index]
            if target.index > page.index and (
                target.start <= page.start
                and target.end >= page.end
                or target.start == 1
                and target.end == target.total
            ):
                newer = target
        if anchor is page and newer is None:
            continue
        message = projected[page.index]
        assert isinstance(message, ToolMessage) and isinstance(message.content, str)
        reference: dict[str, JsonValue] = {
            **(
                {"source_artifact_id": page.path, "offset": page.start, "end_offset": page.end}
                if page.artifact
                else {"path": page.path, "lines": [page.start, page.end]}
            ),
            "digest": page.digest,
            **(
                {
                    "superseded_by_read_tool_call_id": newer.call_id,
                    "current_digest": newer.digest,
                    "notice": "Historical bytes, not current source. A later successful read "
                    "of this path is retained inline. Recover this exact older observation "
                    "with read_artifact when comparing versions; this is not a new read or pass.",
                }
                if newer is not None
                else {
                    "retained_read_tool_call_id": anchor.call_id,
                    "notice": "Identical page remains in the referenced tool result. "
                    "The original bytes are also recoverable with read_artifact.",
                }
            ),
        }
        # Avoid producing an artifact or a larger input for short duplicate pages.
        if len(message.content) <= len(canonical_json(reference)) + 128:
            continue
        artifact_id = await publish(message)
        content = canonical_json({**reference, "artifact_id": artifact_id})
        detail = ToolPreview(
            message.id, message.tool_call_id, artifact_id, len(message.content), len(content)
        )
        projected[page.index] = message.model_copy(
            update={
                "content": content,
                "additional_kwargs": {
                    **message.additional_kwargs,
                    "zeek_tool_preview": {
                        "artifact_id": artifact_id,
                        "original_chars": detail.original_chars,
                        "retained_chars": detail.retained_chars,
                        "projection_digest": content_digest(content),
                        "structured": True,
                        "kind": "superseded_read" if newer is not None else "duplicate_read",
                    },
                },
            }
        )
        previews.append(detail)
    projected = project_browser_history(projected, receipt_readback=receipt_readback)
    if publish_input is not None:
        projected = await project_browser_inputs(projected, publish_input)
    return project_tool_images(
        projected, image_readback=image_readback, readable_image_types=readable_image_types
    ), previews
