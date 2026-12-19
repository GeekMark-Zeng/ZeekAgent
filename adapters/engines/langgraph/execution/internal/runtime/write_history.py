"""Archive superseded successful write inputs in a reversible model-only projection."""

import json
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import canonical_json

MAX_INLINE_SNAPSHOT_BYTES = 32768
EXPANDED_INLINE_SNAPSHOT_BYTES = 65536
MIN_SAVED_CHARS = 1024
PAYLOAD_FIELDS = frozenset({"content", "old_text", "new_text", "edits"})


@dataclass(frozen=True)
class CompletedWrite:
    message_index: int
    result_index: int
    call: dict[str, Any]
    receipt: dict[str, Any]


def completed_writes(messages: list[AnyMessage]) -> dict[str, list[CompletedWrite]]:
    """Only pair unambiguous fully resolved exchanges with successful native receipts."""
    counts = Counter(
        call.get("id")
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
    )
    results: dict[str, list[int]] = defaultdict(list)
    for index, message in enumerate(messages):
        if isinstance(message, ToolMessage):
            results[message.tool_call_id].append(index)
    groups: dict[str, list[CompletedWrite]] = defaultdict(list)
    for index, message in enumerate(messages):
        if not isinstance(message, AIMessage) or message.invalid_tool_calls:
            continue
        if any(
            not isinstance(identifier := call.get("id"), str)
            or not identifier
            or counts[identifier] != 1
            or len(results[identifier]) != 1
            or results[identifier][0] <= index
            for call in message.tool_calls
        ):
            continue
        paths = Counter(
            call["args"].get("path")
            for call in message.tool_calls
            if call["name"] in {"write_file", "edit_file"}
            and isinstance(call["args"].get("path"), str)
        )
        for call in message.tool_calls:
            if call["name"] not in {"write_file", "edit_file"}:
                continue
            path = call["args"].get("path")
            identifier = call.get("id")
            assert isinstance(identifier, str)
            result_index = results[identifier][0]
            result = messages[result_index]
            if (
                not isinstance(path, str)
                or not path
                or paths[path] != 1
                or not isinstance(result, ToolMessage)
                or result.status == "error"
                or not isinstance(result.content, str)
            ):
                continue
            try:
                receipt = json.loads(result.content)
            except (ValueError, RecursionError):
                continue
            if (
                not isinstance(receipt, dict)
                or receipt.get("status") != "succeeded"
                or receipt.get("path") != path
                or not isinstance(receipt.get("digest"), str)
                or receipt.get("snapshot_status", "complete") != "complete"
                or not isinstance(receipt.get("after_file_artifact_id"), str)
            ):
                continue
            groups[path].append(CompletedWrite(index, result_index, dict(call), receipt))
    return groups


async def snapshot_text(
    artifacts: ArtifactService,
    session_id: str,
    path: str,
    latest: CompletedWrite,
    max_snapshot_bytes: int,
) -> str | None:
    """Use only bounded, digest-verified bytes belonging to the receipt's file snapshot."""
    receipt = latest.receipt
    try:
        artifact = await artifacts.get(receipt["after_file_artifact_id"])
        if (
            artifact.status != "ready"
            or artifact.byte_length > max_snapshot_bytes
            or artifact.origin.get("kind") != "snapshot"
            or artifact.origin.get("snapshot_role") != "file"
            or artifact.origin.get("session_id") != session_id
            or artifact.origin.get("snapshot_id") != receipt.get("after_snapshot_id")
            or artifact.filename != path
            or artifact.digest != receipt["digest"]
        ):
            return None
        _, data = await artifacts.content(artifact.id)
        return data.decode("utf-8")
    except (ServiceError, OSError, ValueError):
        # Missing snapshots must never make context less complete.
        return None


def archived_arguments(call: dict[str, Any], artifact_id: str) -> dict[str, Any]:
    marker = (
        "[Archived input of this completed operation; superseded by a later file snapshot. "
        f"Read original arguments with read_artifact(artifact_id='{artifact_id}').]"
    )
    arguments = dict(call["args"])
    for key, value in arguments.items():
        if key not in PAYLOAD_FIELDS or value is None:
            continue
        # Keep the native batch shape when replacing archived edit payloads.
        # These historical placeholders describe archived inputs, never live edits.
        arguments[key] = [{"old_text": marker, "new_text": marker}] if key == "edits" else marker
    return arguments


def replace_calls(
    message: AIMessage,
    replacements: dict[str, dict[str, Any]],
    *,
    names: dict[str, str] | None = None,
) -> AIMessage:
    """Keep native provider tool blocks consistent with LangChain's normalized calls."""
    names = names or {}
    calls = []
    for call in message.tool_calls:
        key_id = call.get("id") or ""
        replacement = replacements.get(key_id)
        calls.append(
            {**call, "name": names.get(key_id, call["name"]), "args": replacement}
            if replacement is not None
            else call
        )
    content = message.content
    if isinstance(content, list):
        blocks: list[str | dict[str, Any]] = []
        for block in content:
            if isinstance(block, dict):
                kind = block.get("type")
                identifier = block.get("call_id") if kind == "function_call" else block.get("id")
                if identifier in replacements and kind in {
                    "tool_use",
                    "tool_call",
                    "function_call",
                }:
                    if identifier in names:
                        block = {**block, "name": names[identifier]}
                    if kind == "function_call":
                        block = {**block, "arguments": canonical_json(replacements[identifier])}
                    else:
                        key = "input" if kind == "tool_use" else "args"
                        block = {**block, key: replacements[identifier]}
            blocks.append(block)
        content = blocks
    extra = dict(message.additional_kwargs)
    if isinstance(extra.get("tool_calls"), list):
        extra["tool_calls"] = [
            {
                **call,
                "function": {
                    **call["function"],
                    **({"name": names[call["id"]]} if call["id"] in names else {}),
                    "arguments": canonical_json(replacements[call["id"]]),
                },
            }
            if isinstance(call, dict)
            and call.get("id") in replacements
            and isinstance(call.get("function"), dict)
            else call
            for call in extra["tool_calls"]
        ]
    return message.model_copy(
        update={"tool_calls": calls, "content": content, "additional_kwargs": extra}
    )


async def project_write_history(
    messages: list[AnyMessage],
    *,
    artifacts: ArtifactService,
    session_id: str,
    publish: Callable[[dict[str, Any]], Awaitable[str]],
    max_snapshot_bytes: int = MAX_INLINE_SNAPSHOT_BYTES,
) -> tuple[list[AnyMessage], list[Diagnostic]]:
    projected = list(messages)
    diagnostics = []
    replacements: dict[int, dict[str, dict[str, Any]]] = defaultdict(dict)
    for path, group in completed_writes(messages).items():
        if len(group) < 2:
            continue
        latest = group[-1]
        # A full write already provides the content anchor. Otherwise a verified
        # bounded snapshot can replace an entire old edit chain without a reread.
        text = None
        if latest.call["name"] != "write_file" or not isinstance(
            latest.call["args"].get("content"), str
        ):
            text = await snapshot_text(artifacts, session_id, path, latest, max_snapshot_bytes)
        if text is not None:
            candidates = group[:-1]
        else:
            anchors = [
                index
                for index, item in enumerate(group)
                if item.call["name"] == "write_file"
                and isinstance(item.call["args"].get("content"), str)
                and item.call["args"].get("encoding", "utf-8") == "utf-8"
            ]
            candidates = group[: anchors[-1]] if anchors else []
        if not candidates:
            continue
        # An unresolved/failed later call remains verbatim. Never use it as proof
        # of a newer file state or erase its diagnostic evidence.
        candidates = [
            item for item in candidates if any(key in item.call["args"] for key in PAYLOAD_FIELDS)
        ]
        saved = sum(
            len(canonical_json(item.call["args"]))
            - len(canonical_json(archived_arguments(item.call, "artifact_" + "0" * 64)))
            for item in candidates
        )
        snapshot_cost = len(canonical_json(text)) + 300 if text is not None else 0
        if saved - snapshot_cost < MIN_SAVED_CHARS:
            continue
        for item in candidates:
            artifact_id = await publish(item.call)
            args = archived_arguments(item.call, artifact_id)
            replacements[item.message_index][item.call["id"]] = args
            diagnostics.append(
                Diagnostic(
                    code="write_history",
                    severity="info",
                    message="Superseded successful write input is archived; the latest full file "
                    "snapshot and operation receipts remain in model context.",
                    details={
                        "message_id": messages[item.message_index].id,
                        "tool_call_id": item.call["id"],
                        "path": path,
                        "artifact_id": artifact_id,
                        "original_chars": len(canonical_json(item.call["args"])),
                        "retained_chars": len(canonical_json(args)),
                    },
                )
            )
        if text is not None:
            result = messages[latest.result_index]
            assert isinstance(result, ToolMessage)
            projected[latest.result_index] = result.model_copy(
                update={
                    "content": canonical_json(
                        {
                            **latest.receipt,
                            "file_snapshot": {
                                "text": text,
                                "notice": "Complete file after this successful operation. "
                                "Later calls or external changes may supersede it.",
                            },
                        }
                    )
                }
            )
    for index, calls in replacements.items():
        message = projected[index]
        assert isinstance(message, AIMessage)
        projected[index] = replace_calls(message, calls)
    return projected, diagnostics
