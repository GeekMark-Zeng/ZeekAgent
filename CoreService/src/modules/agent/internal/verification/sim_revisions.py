"""Request-local aliases for exact file revisions. No filesystem lookup or optimistic rebase."""

import json
import re
from collections import Counter
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.file_tools import WRITE_TOOLS
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.modules.agent.internal.verification.sim_test_sets import SuiteOffers

RevisionMap = dict[tuple[str, str], str]
FILE_VIEWS = frozenset({"read_file", "write_file", "edit_file"})
POSSIBLE_WRITES = WRITE_TOOLS | {"run_shell", "git_pull", "run_workflow"}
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
    messages: Sequence[AnyMessage],
    run_id: str,
    generation: int,
    invocation: str,
    *,
    suites: SuiteOffers | None = None,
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
    calls: dict[str, tuple[str, str, dict[str, Any]]] = {}
    candidates: dict[tuple[str, str], list[tuple[int, str, dict[str, Any]]]] = {}
    validations: dict[str, list[str]] = {}
    writes: dict[str, tuple[str, dict[str, Any]]] = {}
    effects: dict[int, tuple[str, dict[str, Any]]] = {}
    impacts: dict[int, list[str]] = {}
    for i, m in enumerate(messages):
        if isinstance(m, AIMessage) and not m.invalid_tool_calls:
            for c in m.tool_calls:
                key, path = c.get("id"), c["args"].get("path")
                if suites and key and c["name"] in POSSIBLE_WRITES:
                    writes[key] = c["name"], c["args"]
                if suites and key and c["name"] == "run_validation":
                    inputs = c["args"].get("input_paths")
                    if isinstance(inputs, list) and all(isinstance(p, str) for p in inputs):
                        validations[key] = inputs
                if (
                    key
                    and counts[key] == receipts[key] == 1
                    and c["name"] in FILE_VIEWS
                    and isinstance(path, str)
                ):
                    calls[key] = c["name"], path, c["args"]
        if not isinstance(m, ToolMessage):
            continue
        if suites:
            effect = writes.pop(m.tool_call_id, None)
            if effect and m.name in (None, effect[0]):
                effects[i] = effect
            elif effect or (m.name and m.name in POSSIBLE_WRITES):
                effects[i] = (m.name or "", {})
        if (
            suites
            and m.tool_call_id in validations
            and m.status == "success"
            and (
                m.additional_kwargs.get("zeek_tool_observation")
                == {
                    "tool": "run_validation",
                    "run_id": run_id,
                    "generation": generation,
                    "invocation_id": invocation,
                }
            )
        ):
            suites.validated(
                validations.pop(m.tool_call_id),
                m.additional_kwargs.get("zeek_assertions"),
                invocation,
            )
        if m.tool_call_id not in calls:
            continue
        name, path, args = calls[m.tool_call_id]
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
        if suites and name != "read_file" and digest != args.get("expected_digest"):
            impacts[i] = suites.changed(path)
        candidates.setdefault((path, ref), []).append((i, digest, row))
    revisions: RevisionMap = {}
    ordered: dict[int, tuple[str, dict[str, Any]]] = {}
    for (path, ref), entries in candidates.items():
        if len({digest for _, digest, _ in entries}) != 1:
            continue
        for i, digest, row in entries:
            revisions[path, ref] = digest
            ordered[i] = path, {**row, "revision_ref": ref}
    for i in sorted(ordered.keys() | effects.keys()):
        if i not in ordered:
            assert suites is not None
            suites.invalidate(*effects[i])
            continue
        path, row = ordered[i]
        message = messages[i]
        assert isinstance(message, ToolMessage)
        if suites is not None:
            tool, _, args = calls[message.tool_call_id]
            suites.observe(path, tool, args, row)
            if impacts.get(i):
                row["check_changed_inputs"] = impacts[i]
        result[i] = message.model_copy(update={"content": canonical_json(row)})
    return result, revisions
