"""Retain executed evidence for report recovery without replaying binary image payloads."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from pydantic import JsonValue

from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.modules.context.internal.runtime.browser_history import project_browser_history
from zeekagent.modules.context.internal.runtime.review_read_context import project_read_pages

MAX_SOURCE_PREVIEW_CHARS = 8192
MAX_SOURCE_RESULT_CHARS = 1024
SOURCE_PREVIEW_TOOLS = frozenset({"read_file", "list_directory"})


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


def report_context(
    messages: Sequence[AnyMessage],
    *,
    receipt_readback: bool = False,
    reuse_artifact_reads: bool = False,
    compact_writes: bool = False,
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
    if receipt_readback and compact_writes:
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
    for i, original, message in zip(
        reversed(range(len(messages))), reversed(originals), reversed(messages), strict=True
    ):
        if not isinstance(message, ToolMessage):
            continue
        text = message.text
        call: Mapping[str, Any] = calls.get(message.tool_call_id, {})
        name = message.name or call.get("name", "")
        source_preview = name in SOURCE_PREVIEW_TOOLS
        truncated = source_preview and len(text) > MAX_SOURCE_RESULT_CHARS
        item: dict[str, JsonValue] = {
            "tool_call_id": message.tool_call_id,
            "tool_name": name,
            "status": message.status,
            "result": text if not truncated else text[:512] + "\n[Middle omitted]\n" + text[-256:],
            "result_truncated": truncated,
            "result_digest": content_digest(original.text if original is not message else text),
            **({"result_indexed": True} if original is not message else {}),
        }
        if not source_preview and call:
            short = (
                _write_reference(call, message)
                if references.get(message.tool_call_id, i) < i
                else None
            )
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
