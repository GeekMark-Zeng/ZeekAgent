"""Request-local aliases for exact file revisions. No filesystem lookup or optimistic rebase."""

import json
import re
from collections import Counter
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.serialization import canonical_json, content_digest

RevisionMap = dict[tuple[str, str], str]
FILE_VIEWS = frozenset({"read_file", "write_file", "edit_file"})
REVISION = r"^rev:[a-f0-9]{16}$"


def offer_revisions(schema: dict[str, Any]) -> dict[str, Any]:
    properties = schema["properties"]
    if "expected_digest" not in properties:
        return schema
    field = {
        "description": "Use revision_ref from this file's latest result or its full SHA-256.",
        "anyOf": [properties["expected_digest"], {"type": "string", "pattern": REVISION}],
    }
    return {**schema, "properties": {**properties, "expected_digest": field}}


def project_revisions(
    messages: Sequence[AnyMessage], run_id: str, generation: int, invocation: str
) -> tuple[list[AnyMessage], RevisionMap]:
    """Only use paired, visible native file receipts from this exact execution."""
    result = list(messages)
    counts = Counter(
        c.get("id")
        for m in messages
        if isinstance(m, AIMessage)
        for c in m.tool_calls
        if c["name"] in FILE_VIEWS
    )
    # A context operation can reuse an ID in a different response. It is never
    # a file receipt. Restored and pinned originals keep the same revision.
    receipts = Counter(
        m.tool_call_id
        for m in messages
        if isinstance(m, ToolMessage) and (m.name is None or m.name in FILE_VIEWS)
    )
    calls: dict[str, tuple[str, str]] = {}
    candidates: dict[tuple[str, str], list[tuple[int, str, dict[str, Any]]]] = {}
    for i, m in enumerate(messages):
        if isinstance(m, AIMessage) and not m.invalid_tool_calls:
            for c in m.tool_calls:
                key, path = c.get("id"), c["args"].get("path")
                if (
                    key
                    and counts[key] == receipts[key] == 1
                    and c["name"] in FILE_VIEWS
                    and isinstance(path, str)
                ):
                    calls[key] = c["name"], path
        if not isinstance(m, ToolMessage) or m.tool_call_id not in calls:
            continue
        name, path = calls[m.tool_call_id]
        if (
            m.status != "success"
            or not isinstance(m.content, str)
            or m.name not in (None, name)
            or "zeek_tool_preview" in m.additional_kwargs
            or m.additional_kwargs.get("zeek_tool_observation")
            != {
                "tool": name,
                "run_id": run_id,
                "generation": generation,
                "invocation_id": invocation,
            }
        ):
            continue
        try:
            validate_snapshot_path(path)
            row = json.loads(m.content)
        except (RecursionError, ValueError):
            continue
        if not (
            isinstance(row, dict)
            and row.get("path") == path
            and "revision_ref" not in row
            and isinstance(digest := row.get("digest"), str)
            and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
            and (
                name == "read_file" or row.get("status") == "succeeded" and row.get("operation_id")
            )
        ):
            continue
        stamp = content_digest([run_id, generation, invocation, path, digest])
        ref = "rev:" + stamp[7:23]
        candidates.setdefault((path, ref), []).append((i, digest, row))
    revisions: RevisionMap = {}
    for (path, ref), entries in candidates.items():
        if len({digest for _, digest, _ in entries}) != 1:
            continue
        for i, digest, row in entries:
            revisions[path, ref] = digest
            result[i] = messages[i].model_copy(
                update={"content": canonical_json({**row, "revision_ref": ref})}
            )
    return result, revisions
