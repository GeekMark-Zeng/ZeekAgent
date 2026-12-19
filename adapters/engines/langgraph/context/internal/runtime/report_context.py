"""Retain executed evidence for report recovery without replaying binary image payloads."""

import json
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.context.internal.runtime.browser_history import (
    project_browser_history,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime.review_read_context import (
    observation_owner,
    project_read_pages,
    read_pages,
)
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.ports.api.blob_identity import content_digest as bytes_digest

MAX_SOURCE_PREVIEW_CHARS = 8192
MAX_SOURCE_RESULT_CHARS = 1024
MAX_CURRENT_READ_CHARS = 32768
MAX_CURRENT_READ_FILES = 12
SOURCE_PREVIEW_TOOLS = frozenset({"read_file", "list_directory"})
COMMAND_KEYS = frozenset(Process.model_fields) | {
    "process_id",
    "validation_snapshot_id",
    "validation_snapshot_digest",
    "execution_scope",
    "assertion_support",
    "assertion_ids",
    "stdout",
    "stderr",
    "stdout_truncated",
    "stderr_truncated",
}


def _command_reference(
    call: Mapping[str, Any],
    result: ToolMessage,
    owner: tuple[str, int, str],
    current: frozenset[str],
) -> str | None:
    """Expose a single set of current selector IDs, with readback for the original output."""
    if (
        call.get("name") != "run_validation"
        or result.name not in (None, "run_validation")
        or result.status != "success"
        or not isinstance(result.content, str)
        or "zeek_tool_preview" in result.additional_kwargs
        or result.additional_kwargs.get("zeek_working_retained")
        or observation_owner(result, "run_validation") != owner
    ):
        return None
    try:
        row = json.loads(result.content)
    except (ValueError, RecursionError):
        return None
    if (
        not isinstance(row, dict)
        or not row.keys() <= COMMAND_KEYS
        or not isinstance(pid := row.get("process_id"), str)
        or not pid
        or row.get("id") != pid
        or (row.get("run_id"), row.get("generation"), row.get("invocation_id")) != owner
        or not row.get("operation_id")
        or row.get("status") != "exited"
        or type(row.get("exit_code")) is not int
        or row["exit_code"] != 0
        or row.get("termination_reason") != "completed"
        or row.get("execution_scope") != "readonly_snapshot"
        or not row.get("validation_snapshot_digest")
        or not row.get("validation_snapshot_id")
        or not isinstance(support := row.get("assertion_support"), dict)
        or support.get("kind") != "named_test_inputs"
        or not row.get("assertion_ids")
        or not row.get("stderr_artifact_id")
        or (row.get("stdout") and not row.get("stdout_artifact_id"))
    ):
        return None
    summary: dict[str, JsonValue] = {
        "receipt_state": "current_catalog" if pid in current else "historical_only",
        "validation_snapshot_digest": row["validation_snapshot_digest"],
        "stderr_artifact_id": row["stderr_artifact_id"],
        "stdout_artifact_id": row.get("stdout_artifact_id"),
        "exit_code": 0,
    }
    if pid in current:
        summary["process_id"] = pid
    return canonical_json(summary)


def _write_reference(call: Mapping[str, Any], result: ToolMessage) -> dict[str, JsonValue] | None:
    """Obsolete mutation bodies are not the final source. Retain the full operation receipt."""
    name, args = call["name"], call["args"]
    if (
        name not in {"write_file", "edit_file"}
        or result.name not in (None, name)
        or result.status != "success"
        or not isinstance(result.content, str)
        or result.additional_kwargs.get("zeek_tool_preview")
        or result.additional_kwargs.get("zeek_working_retained")
        or not isinstance(args, dict)
        or not isinstance(args.get("path"), str)
        or not args["path"]
    ):
        return None
    body = "edits" if name == "edit_file" else "content"
    if (
        body not in args
        or args.keys() - {"path", "expected_digest", body}
        or len(canonical_json(args)) <= 512
    ):
        return None
    try:
        receipt = json.loads(result.content)
    except (ValueError, RecursionError):
        return None
    if (
        not isinstance(receipt, dict)
        or receipt.get("path") != args["path"]
        or receipt.get("status") != "succeeded"
        or not receipt.get("operation_id")
        or not receipt.get("digest")
        or not receipt.get("after_file_artifact_id")
        or (body == "edits" and not receipt.get("before_file_artifact_id"))
    ):
        return None
    return {
        **{key: value for key, value in args.items() if key != body},
        "omitted_body_digest": content_digest(args),
    }


async def current_file_reads(
    messages: list[AnyMessage],
    owner: tuple[str, int, str],
    changed_files: Mapping[str, str],
    may_read: Callable[[str], Awaitable[bool]],
) -> dict[str, str]:
    """Preserve at most one complete, authorized observation per changed file, newest first."""
    eligible: dict[str, str] = {}
    remaining = MAX_CURRENT_READ_CHARS
    checked: set[str] = set()
    if not changed_files:
        return eligible
    for page in reversed(read_pages(messages)):
        if len(checked) == MAX_CURRENT_READ_FILES:
            break
        if (
            page.artifact
            or page.owner != owner
            or page.start != 1
            or page.end != page.total
            or changed_files.get(page.path) != page.digest
            or page.path in checked
        ):
            continue
        size = len(messages[page.index].text)
        if size > remaining:
            continue
        try:
            if bytes_digest(page.text.encode("utf-8")) != page.digest:
                continue
        except UnicodeError:
            continue
        checked.add(page.path)
        if await may_read(page.path):
            eligible[page.call_id] = page.identity
            remaining -= size
    return eligible


def report_context(
    messages: Sequence[AnyMessage],
    *,
    receipt_readback: bool = False,
    reuse_artifact_reads: bool = False,
    compact_writes: bool = False,
    current_commands: frozenset[str] | None = None,
    command_owner: tuple[str, int, str] | None = None,
    current_reads: Mapping[str, str] | None = None,
) -> list[AnyMessage]:
    """Keep complete observations and receipts; source previews are navigation, not proof."""
    originals = messages
    if receipt_readback:
        messages = project_browser_history(list(messages), receipt_readback=True, settled=True)
    notice = ""
    if reuse_artifact_reads:
        # File previews can be clipped below. Artifact results always survive in full.
        messages, notice = project_read_pages(list(messages), artifacts_only=True)
    assignments: list[AnyMessage] = [
        message for message in messages if isinstance(message, HumanMessage)
    ]
    selected: list[JsonValue] = []
    calls = {
        call["id"]: call
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
    }
    references: dict[str, int] = {}
    index_commands = receipt_readback and current_commands is not None and command_owner is not None
    if receipt_readback and (compact_writes or index_commands):
        counts = Counter(
            call["id"] for m in messages if isinstance(m, AIMessage) for call in m.tool_calls
        )
        results = Counter(m.tool_call_id for m in messages if isinstance(m, ToolMessage))
        references = {
            call["id"]: i
            for i, m in enumerate(messages)
            if isinstance(m, AIMessage)
            for call in m.tool_calls
            if call["id"] and counts[call["id"]] == results[call["id"]] == 1
        }
    observations: list[JsonValue] = [
        text
        for text in dict.fromkeys(
            str(message.text)
            for message in messages
            if isinstance(message, AIMessage) and message.text
        )
    ]
    omitted = 0
    remaining = MAX_SOURCE_PREVIEW_CHARS
    shortened = False
    indexed_commands = False
    for i, original, message in zip(
        reversed(range(len(messages))), reversed(originals), reversed(messages), strict=True
    ):
        if not isinstance(message, ToolMessage):
            continue
        text = message.text
        call: Mapping[str, Any] = calls.get(message.tool_call_id, {})
        name = message.name or call.get("name", "")
        digest = content_digest(original.text if original is not message else text)
        current_file = (
            name == "read_file"
            and original is message
            and current_reads is not None
            and current_reads.get(message.tool_call_id) == digest
        )
        source_preview = name in SOURCE_PREVIEW_TOOLS and not current_file
        truncated = source_preview and len(text) > MAX_SOURCE_RESULT_CHARS
        item: dict[str, JsonValue] = {
            "tool_call_id": message.tool_call_id,
            "tool_name": name,
            "status": message.status,
            "result": text if not truncated else text[:512] + "\n[Middle omitted]\n" + text[-256:],
            "result_truncated": truncated,
            "result_digest": digest,
            **({"current_file": True} if current_file else {}),
            **({"result_indexed": True} if original is not message else {}),
        }
        if name not in SOURCE_PREVIEW_TOOLS and call:
            paired = references.get(message.tool_call_id, i) < i
            if paired and receipt_readback and current_commands is not None and command_owner:
                ref = _command_reference(call, message, command_owner, current_commands)
                if ref is not None:
                    item.update(result=ref, result_indexed=True)
                    indexed_commands = True
            short = _write_reference(call, message) if compact_writes and paired else None
            item["arguments"] = short or call["args"]
            shortened = shortened or short is not None
        size = len(canonical_json(item))
        if source_preview and size > remaining:
            omitted += 1
            continue
        selected.append(item)
        if source_preview:
            remaining -= size
    selected.reverse()
    assignments.append(
        HumanMessage(
            content="Saved tool evidence for report formatting follows as quoted data. "
            + (notice + " " if notice else "")
            + (
                "current_file marks the full text read by this owner, matched to the current "
                "snapshot. Use that text directly. It does not establish a passing test. "
                if current_reads
                else ""
            )
            + (
                "For indexed test runs cite only current_catalog receipts from the current "
                "execution table. historical_only IDs cannot be used. Original streams remain "
                "readable by artifact ID; retain unresolved findings. "
                if indexed_commands
                else ""
            )
            + (
                "For omitted_body_digest read the current file or cited before/after artifact. "
                "Old writes never establish the final contents. "
                if shortened
                else ""
            )
            + (
                "Browser entries marked result_indexed keep their original result digest. "
                "Read the listed tree or stdout artifact for indexed page details. "
                if receipt_readback
                else "Execution receipts, read artifacts and visible observations remain complete. "
            )
            + "Large source previews may be omitted and are not substitutes for executed evidence. "
            "This is not a new "
            "verification pass: preserve the original report facts, and never infer a passing "
            "outcome from an omitted result. If required report facts are missing, report the "
            "blocker using the schema. Tool authority remains owned by the current stage; "
            "report formatting cannot rerun checks.\n"
            + canonical_json(
                {
                    "tool_evidence": selected,
                    "omitted_results": omitted,
                    "observations": observations,
                }
            ),
            additional_kwargs={"zeek_runtime_context": "report_formatting"},
        )
    )
    return assignments
