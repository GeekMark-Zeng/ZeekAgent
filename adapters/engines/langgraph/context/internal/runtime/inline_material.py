"""Use only byte-identical text already present earlier in this exact provider request."""

import json
from collections import Counter
from dataclasses import dataclass

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.context.internal.runtime.review_read_context import (
    ReadPage,
    observation_owner,
    read_pages,
)
from zeekagent.adapters.engines.langgraph.execution.api.write_history import completed_writes
from zeekagent.domain.serialization import canonical_json
from zeekagent.ports.api.blob_identity import content_digest

Owner = tuple[str, int, str]
Key = tuple[Owner, bool, str, str]


@dataclass(frozen=True, slots=True)
class VisibleBody:
    call_id: str
    field: str
    text: str

    def covers(self, page: ReadPage) -> bool:
        if page.artifact:
            return len(self.text) == page.total and self.text[page.start : page.end] == page.text
        lines = self.text.removeprefix("\ufeff").splitlines(keepends=True)
        return len(lines) == page.total and "".join(lines[page.start - 1 : page.end]) == page.text


def _body_digest(text: str) -> str | None:
    try:
        return content_digest(text.encode("utf-8"))
    except UnicodeError:
        return None


def _writes(messages: list[AnyMessage]) -> dict[int, dict[Key, VisibleBody]]:
    writes: dict[int, dict[Key, VisibleBody]] = {}
    for path, entries in completed_writes(messages).items():
        for entry in entries:
            result = messages[entry.result_index]
            assert isinstance(result, ToolMessage)
            tool = entry.call["name"]
            owner = observation_owner(result, tool)
            if (
                not owner
                or result.name not in (None, tool)
                or not entry.receipt.get("operation_id")
                or "zeek_tool_preview" in result.additional_kwargs
            ):
                continue
            snapshot = entry.receipt.get("file_snapshot")
            args = entry.call["args"]
            if isinstance(snapshot, dict):
                text, field = snapshot.get("text"), "result.file_snapshot.text"
            elif tool == "write_file" and args.get("encoding", "utf-8") == "utf-8":
                text, field = args.get("content"), "arguments.content"
            else:
                continue
            digest = entry.receipt["digest"]
            if not isinstance(text, str) or _body_digest(text) != digest:
                continue
            source = VisibleBody(entry.call["id"], field, text)
            artifact_id = entry.receipt["after_file_artifact_id"]
            writes[entry.result_index] = {
                (owner, False, path, digest): source,
                (owner, True, artifact_id, digest): source,
            }
    return writes


def _streams(messages: list[AnyMessage]) -> dict[int, dict[Key, VisibleBody]]:
    calls = Counter(c.get("id") for m in messages if isinstance(m, AIMessage) for c in m.tool_calls)
    results = Counter(m.tool_call_id for m in messages if isinstance(m, ToolMessage))
    visible: dict[int, dict[Key, VisibleBody]] = {}
    known: set[str] = set()
    for i, msg in enumerate(messages):
        if isinstance(msg, AIMessage) and not msg.invalid_tool_calls:
            known.update(
                key
                for c in msg.tool_calls
                if (key := c.get("id")) and c["name"] == "run_validation"
            )
        if (
            not isinstance(msg, ToolMessage)
            or msg.tool_call_id not in known
            or calls[msg.tool_call_id] != 1
            or results[msg.tool_call_id] != 1
            or msg.name not in (None, "run_validation")
            or msg.status != "success"
            or not isinstance(msg.content, str)
            or "zeek_tool_preview" in msg.additional_kwargs
        ):
            continue
        owner = observation_owner(msg, "run_validation")
        if not owner:
            continue
        try:
            data = json.loads(msg.content)
        except (ValueError, RecursionError):
            continue
        if (
            not isinstance(data, dict)
            or (data.get("run_id"), data.get("generation"), data.get("invocation_id")) != owner
            or data.get("execution_scope") != "readonly_snapshot"
            or data.get("status") != "exited"
            or data.get("termination_reason") != "completed"
            or type(data.get("exit_code")) is not int
            or data["exit_code"] != 0
        ):
            continue
        for stream in ("stdout", "stderr"):
            text, identifier = data.get(stream), data.get(stream + "_artifact_id")
            if (
                isinstance(text, str)
                and isinstance(identifier, str)
                and data.get(stream + "_truncated") is False
                and (digest := _body_digest(text))
            ):
                visible.setdefault(i, {})[owner, True, identifier, digest] = VisibleBody(
                    msg.tool_call_id, "result." + stream, text
                )
    return visible


def inline_material(messages: list[AnyMessage]) -> tuple[list[AnyMessage], int]:
    """Project after summary/working-set selection. Never store references in the checkpoint."""
    pages = {
        page.index: page for page in read_pages(messages) if page.owner and len(page.text) >= 256
    }
    if not pages:
        return messages, 0
    anchors = _writes(messages)
    if any(page.artifact for page in pages.values()):
        anchors.update(_streams(messages))
    if not anchors:
        return messages, 0
    saved = 0
    projected = list(messages)
    retained: dict[Key, VisibleBody] = {}
    for i, msg in enumerate(messages):
        if i in anchors:
            retained.update(anchors[i])
        page = pages.get(i)
        if not page or not page.owner:
            continue
        body = retained.get((page.owner, page.artifact, page.path, page.digest))
        if not body or not body.covers(page):
            continue
        assert isinstance(msg, ToolMessage) and isinstance(msg.content, str)
        data = json.loads(msg.content)
        del data["text"]
        data["text_ref"] = {
            "tool_call_id": body.call_id,
            "field": body.field,
            "range": "offset to next_offset or end" if page.artifact else "one-based lines",
        }
        if not page.artifact:
            data["end_line"] = page.end
        encoded = canonical_json(data)
        if len(encoded) >= len(msg.content):
            continue
        saved += len(msg.content) - len(encoded)
        projected[i] = msg.model_copy(
            update={
                "content": encoded,
                "additional_kwargs": {**msg.additional_kwargs, "zeek_inline_material": True},
            }
        )
    return projected, saved
