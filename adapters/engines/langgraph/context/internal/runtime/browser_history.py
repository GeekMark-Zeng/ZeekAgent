"""Keep the latest browser observation inline and older trees in existing artifacts."""

import json
from collections import Counter
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_groups import (
    native_groups,
)
from zeekagent.adapters.engines.langgraph.execution.api.write_history import replace_calls
from zeekagent.domain.serialization import canonical_json
from zeekagent.security.browser_evidence import project_browser_report

TREE_FIELDS = frozenset(
    {
        "artifact_id",
        "complete",
        "text",
        "text_in_artifact",
        "unified_diff",
        "base_step",
        "base_snapshot",
    }
)
ARTIFACT_FIELDS = frozenset({"artifact_id", "filename", "media_type", "digest"})


def completed_browser_outcome(message: ToolMessage, value: dict[str, Any]) -> bool:
    """Only known process exits are eligible; interruptions retain their complete history."""
    exit_code, reason = value.get("exit_code"), value.get("termination_reason")
    return (
        value.get("status") == "exited"
        and type(exit_code) is int
        and (
            message.status == "success"
            and exit_code == 0
            and reason == "completed"
            or message.status == "error"
            and exit_code != 0
            and reason in {"completed", "error"}
        )
    )


async def project_browser_inputs(
    messages: list[AnyMessage], publish: Callable[[dict[str, Any]], Awaitable[str]]
) -> list[AnyMessage]:
    """Archive old settled scenario inputs without replaying or changing their evidence."""
    calls = [call for item in messages if isinstance(item, AIMessage) for call in item.tool_calls]
    counts = Counter(call.get("id") for call in calls)
    latest = next(
        (call.get("id") for call in reversed(calls) if call["name"] == "run_browser"), None
    )
    projected = list(messages)
    offset = 0
    for group in native_groups(messages):
        first = group[0]
        start, offset = offset, offset + len(group)
        if not isinstance(first, AIMessage) or first.invalid_tool_calls:
            continue
        results = [item for item in group[1:] if isinstance(item, ToolMessage)]
        identifiers = {call.get("id") for call in first.tool_calls}
        if (
            len(results) != len(first.tool_calls)
            or identifiers != {item.tool_call_id for item in results}
            or any(counts[identifier] != 1 for identifier in identifiers)
        ):
            continue
        replacements: dict[str, dict[str, Any]] = {}
        for call in first.tool_calls:
            identifier = call.get("id")
            if (
                call["name"] != "run_browser"
                or not isinstance(identifier, str)
                or identifier == latest
            ):
                continue
            result = next(item for item in results if item.tool_call_id == call.get("id"))
            text = result.content if isinstance(result.content, str) else result.text
            try:
                value = json.loads(text)
            except (ValueError, RecursionError):
                continue
            if (
                not isinstance(value, dict)
                or not completed_browser_outcome(result, value)
                or not isinstance(value.get("stdout_artifact_id"), str)
                or not isinstance(call["args"].get("calls"), list)
                or len(canonical_json(call["args"]["calls"])) < 2048
            ):
                continue
            artifact_id = await publish(dict(call))
            replacements[identifier] = {**call["args"], "calls": []}
            content = canonical_json(
                {
                    **value,
                    "archived_scenario": {
                        "artifact_id": artifact_id,
                        "action_count": len(call["args"]["calls"]),
                        "notice": "The completed scenario's original arguments are archived here. "
                        "Its historical calls=[] is a context placeholder, not an executed empty "
                        "inspection. Outcomes and failures remain in the process evidence. Read "
                        "the original arguments before adapting this scenario; do not rerun it "
                        "merely to recover its inputs.",
                    },
                }
            )
            index = start + group.index(result)
            projected[index] = result.model_copy(
                update={
                    "content": content
                    if isinstance(result.content, str)
                    else [{"type": "text", "text": content}, *result.content[1:]]
                }
            )
        if replacements:
            projected[start] = replace_calls(first, replacements)
    return projected


def index_browser_trees(message: ToolMessage, value: dict[str, Any]) -> dict[str, Any]:
    """Keep observations inline and index duplicate tree metadata against native stdout."""
    browser: dict[str, Any] = value["browser"]
    native = message.artifact
    if not isinstance(native, dict) or native.get("native_tool_result") is not True:
        return browser
    try:
        receipt = json.loads(native["preview"])
    except (KeyError, TypeError, ValueError, RecursionError):
        return browser
    if not isinstance(receipt, dict) or not all(
        isinstance(value.get(key), str) and receipt.get(key) == value[key]
        for key in ("process_id", "stdout_artifact_id")
    ):
        return browser
    original_steps = browser.get("steps")
    if not isinstance(original_steps, list):
        return browser
    steps = []
    changed = False
    for step in original_steps:
        if not isinstance(step, dict):
            return browser
        trees, artifacts = step.get("snapshots"), step.get("artifacts", [])
        if (
            not isinstance(trees, list)
            or not trees
            or not all(
                isinstance(tree, dict)
                and tree.get("complete") is True
                and isinstance(tree.get("artifact_id"), str)
                and bool(tree["artifact_id"])
                and tree.keys() <= TREE_FIELDS
                for tree in trees
            )
            or not isinstance(artifacts, list)
            or not all(
                isinstance(item, dict) and isinstance(item.get("artifact_id"), str)
                for item in artifacts
            )
        ):
            steps.append(step)
            continue
        ids = [tree["artifact_id"] for tree in trees]
        indexed = {key: item for key, item in step.items() if key != "snapshots"}
        indexed["snapshot_artifact_ids"] = ids
        if "artifacts" in step:
            tree_ids = set(ids)
            indexed["artifacts"] = [
                item
                for item in artifacts
                if item.get("media_type") != "text/plain"
                or item.get("artifact_id") not in tree_ids
                or not item.keys() <= ARTIFACT_FIELDS
            ]
        steps.append(indexed)
        changed = True
    if not changed:
        return browser
    return {
        **browser,
        "steps": steps,
        "snapshot_representation": "Read a snapshot_artifact_id for the exact page tree, or "
        "stdout_artifact_id for the full original browser report and step metadata.",
    }


def project_browser_history(
    messages: list[AnyMessage], *, receipt_readback: bool = False, settled: bool = False
) -> list[AnyMessage]:
    counts = Counter(
        call.get("id")
        for item in messages
        if isinstance(item, AIMessage)
        for call in item.tool_calls
    )
    eligible: dict[str, dict[str, Any]] = {}
    latest: str | None = None
    for group in native_groups(messages):
        first = group[0]
        if not isinstance(first, AIMessage) or first.invalid_tool_calls:
            continue
        results = [item for item in group[1:] if isinstance(item, ToolMessage)]
        expected = {call.get("id") for call in first.tool_calls}
        if (
            len(results) != len(first.tool_calls)
            or expected != {item.tool_call_id for item in results}
            or any(counts[identifier] != 1 for identifier in expected)
        ):
            continue
        names = {call.get("id"): call["name"] for call in first.tool_calls}
        for result in results:
            if names.get(result.tool_call_id) != "run_browser":
                continue
            latest = result.tool_call_id
            parts = result.content
            text = (
                parts
                if isinstance(parts, str)
                else (
                    parts[0].get("text")
                    if parts and isinstance(parts[0], dict) and parts[0].get("type") == "text"
                    else None
                )
            )
            try:
                value = json.loads(text) if isinstance(text, str) else None
            except (ValueError, RecursionError):
                continue
            if (
                isinstance(value, dict)
                and completed_browser_outcome(result, value)
                and isinstance(value.get("stdout_artifact_id"), str)
                and isinstance(value.get("browser"), dict)
                and value["browser"].get("backend") == "playwright_sdk"
                and (
                    result.status == "success"
                    and not value["browser"].get("error")
                    or result.status == "error"
                    and isinstance(value["browser"].get("error"), str)
                    and bool(value["browser"]["error"])
                )
            ):
                eligible[result.tool_call_id] = value
    projected = []
    for message in messages:
        value = eligible.get(message.tool_call_id) if isinstance(message, ToolMessage) else None
        if value is None or not isinstance(message, ToolMessage):
            projected.append(message)
            continue
        if message.tool_call_id == latest and not settled:
            projected.append(message)
            continue
        browser = index_browser_trees(message, value) if receipt_readback else value["browser"]
        if browser is value["browser"] and message.tool_call_id != latest:
            browser = project_browser_report(browser, review=True)
        if browser == value["browser"]:
            projected.append(message)
            continue
        text = canonical_json({**value, "browser": browser})
        content = (
            text
            if isinstance(message.content, str)
            else [{"type": "text", "text": text}, *message.content[1:]]
        )
        # Pixel visibility is independent of the text projection.
        projected.append(message.model_copy(update={"content": content}))
    return projected
