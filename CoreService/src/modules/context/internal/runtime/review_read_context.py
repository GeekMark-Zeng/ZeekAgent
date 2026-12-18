"""Project identical read pages once after compression, without caching tool execution."""

import json
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, AnyMessage, SystemMessage, ToolMessage

from zeekagent.domain.serialization import canonical_json, content_digest


@dataclass(frozen=True)
class ReadPage:
    index: int
    call_id: str
    path: str
    digest: str
    start: int
    end: int
    total: int
    identity: str
    text: str
    artifact: bool = False
    owner: tuple[str, int, str] | None = None

    @property
    def source(self) -> tuple[bool, str, tuple[str, int, str] | None]:
        return self.artifact, self.path, self.owner


def observation_owner(message: ToolMessage, tool: str) -> tuple[str, int, str] | None:
    marker = message.additional_kwargs.get("zeek_tool_observation")
    if (
        isinstance(marker, dict)
        and marker.get("tool") == tool
        and isinstance(marker.get("run_id"), str)
        and type(marker.get("generation")) is int
        and isinstance(marker.get("invocation_id"), str)
    ):
        return marker["run_id"], marker["generation"], marker["invocation_id"]
    return None


def read_pages(messages: list[AnyMessage], *, artifacts_only: bool = False) -> list[ReadPage]:
    calls: dict[str, str] = {}
    arguments: dict[str, dict[str, Any]] = {}
    counts = Counter(
        call.get("id")
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
    )
    results = Counter(m.tool_call_id for m in messages if isinstance(m, ToolMessage))
    pages = []
    for index, message in enumerate(messages):
        if isinstance(message, AIMessage) and not message.invalid_tool_calls:
            for call in message.tool_calls:
                identifier = call.get("id")
                if identifier and counts[identifier] == 1:
                    calls[identifier] = call["name"]
                    arguments[identifier] = call["args"]
        if (
            not isinstance(message, ToolMessage)
            or calls.get(message.tool_call_id) not in {"read_file", "read_artifact"}
            or results[message.tool_call_id] != 1
            or message.name not in (None, calls[message.tool_call_id])
            or (artifacts_only and calls[message.tool_call_id] != "read_artifact")
            or message.status != "success"
            or not isinstance(message.content, str)
            or "zeek_tool_preview" in message.additional_kwargs
            or message.additional_kwargs.get("zeek_working_retained")
        ):
            continue
        try:
            data = json.loads(message.content)
        except (ValueError, RecursionError):
            continue
        owner = observation_owner(message, calls[message.tool_call_id])
        if "zeek_tool_observation" in message.additional_kwargs and owner is None:
            continue
        artifact = calls[message.tool_call_id] == "read_artifact"
        path_key = "artifact_id" if artifact else "path"
        if not isinstance(data, dict) or not all(
            isinstance(data.get(key), str) for key in (path_key, "digest", "text")
        ):
            continue
        if arguments[message.tool_call_id].get(path_key) != data[path_key]:
            continue
        start = data.get("offset" if artifact else "start_line")
        total = data.get("total_chars" if artifact else "total_lines")
        if (
            type(start) is not int
            or type(total) is not int
            or start < int(not artifact)
            or total < 0
        ):
            continue
        end = start + (len(data["text"]) if artifact else len(data["text"].splitlines()) - 1)
        if end > total or not data["digest"].startswith("sha256:"):
            continue
        cursor = data.get("next_offset" if artifact else "next_line", True)
        if cursor is not None and type(cursor) is not int:
            continue
        if cursor != (end + int(not artifact) if end < total else None):
            continue
        if not artifact and data.keys() != {
            "path",
            "digest",
            "text",
            "start_line",
            "total_lines",
            "next_line",
        }:
            continue
        if artifact and data.keys() != {
            "artifact_id",
            "digest",
            "offset",
            "next_offset",
            "total_chars",
            "text",
        }:
            # Unknown annotations can be material even if the returned text is identical.
            continue
        pages.append(
            ReadPage(
                index,
                message.tool_call_id,
                data[path_key],
                data["digest"],
                start,
                end,
                total,
                content_digest(message.content),
                data["text"],
                artifact,
                owner,
            )
        )
    return pages


def retained_read_pages(pages: list[ReadPage], *, stable: bool = False) -> dict[int, ReadPage]:
    """A reference must retain the exact page bytes in a covering page of this request."""
    groups: dict[tuple[Any, ...], list[ReadPage]] = defaultdict(list)
    versions: dict[tuple[Any, ...], set[str]] = defaultdict(set)
    for page in pages:
        versions[page.source].add(page.digest)
        groups[(page.source, page.digest, page.total)].append(page)
    result = {}
    for candidates in groups.values():
        # Following an edit and revert, preserve the newest matching read.
        first = stable and len(versions[candidates[0].source]) == 1
        anchors: list[ReadPage] = []
        for page in sorted(
            candidates,
            key=lambda item: (item.start - item.end, item.index if first else -item.index),
        ):
            anchor = next(
                (
                    item
                    for item in anchors
                    if item.start <= page.start
                    and item.end >= page.end
                    and (
                        item.text[page.start - item.start : page.end - item.start]
                        if page.artifact
                        else "".join(
                            item.text.splitlines(keepends=True)[
                                page.start - item.start : page.end - item.start + 1
                            ]
                        )
                    )
                    == page.text
                ),
                None,
            )
            if anchor is None:
                anchors.append(page)
                anchor = page
            result[page.index] = anchor
    return result


def project_read_pages(
    messages: list[AnyMessage], *, artifacts_only: bool = False
) -> tuple[list[AnyMessage], str]:
    """Replace exact duplicates only if a covering result survives in the same request."""
    pages = read_pages(messages, artifacts_only=artifacts_only)
    if len(pages) < 2:
        return messages, ""
    projected = list(messages)
    retained = retained_read_pages(pages)
    saved = 0
    for page in reversed(pages):
        anchor = retained[page.index]
        if anchor is page:
            continue
        reference = canonical_json(
            {
                **(
                    {"artifact_id": page.path, "offset": page.start, "end_offset": page.end}
                    if page.artifact
                    else {"path": page.path, "lines": [page.start, page.end]}
                ),
                "digest": page.digest,
                "retained_read_tool_call_id": anchor.call_id,
            }
        )
        original_message = projected[page.index]
        assert isinstance(original_message.content, str)
        reduction = len(original_message.content) - len(reference)
        if reduction > 0:
            saved += reduction
            projected[page.index] = original_message.model_copy(update={"content": reference})
    notice = (
        "Identical file or artifact pages reference retained_read_tool_call_id: complete data "
        "remains in that tool result in this request. This is not a new observation or a "
        "passing conclusion. Reuse those bytes; inspect missing evidence normally."
    )
    if saved <= len(notice):
        return messages, ""
    return projected, notice


class ReviewReadContext(AgentMiddleware[AgentState[Any], Any]):
    """Retain a full page in this request; never substitute an external or stale cache."""

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        projected, notice = project_read_pages(list(request.messages))
        if not notice:
            return await handler(request)
        original = request.system_message
        blocks: list[Any] = list(original.content_blocks) if original else []
        return await handler(
            request.override(
                messages=projected,
                system_message=SystemMessage(
                    content=[*blocks, {"type": "text", "text": notice}],
                    additional_kwargs=dict(original.additional_kwargs) if original else {},
                ),
            )
        )
