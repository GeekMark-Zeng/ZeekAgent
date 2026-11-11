"""Project bounded, user-visible facts from one saved root checkpoint."""

import re
from collections import Counter
from datetime import datetime
from typing import Any

from langgraph.checkpoint.base import CheckpointTuple

from zeekagent.domain.checkpoints import CheckpointPosition
from zeekagent.domain.file_snapshots import validate_snapshot_path

NEXT_POSITIONS: dict[str, CheckpointPosition] = {
    "context": "context",
    "intent": "intent",
    "prepare": "implementation",
    "agent": "implementation",
    "requested_task": "coordination",
    "specialist_results": "coordination",
    "task_boundary": "coordination",
    "coordination_guidance": "coordination",
    "executed": "coordination",
    "verify": "verification",
    "prepare_response": "prepare_response",
    "response": "response",
    "release_reply": "conclusion",
    "conclude": "conclusion",
}
SAVED_STAGES: dict[str, CheckpointPosition] = {
    "implementation": "implementation",
    "verification": "verification",
    "repair": "repair",
    "delivery": "response",
    "complete": "complete",
}


def task_excerpt(user_input: Any) -> str | None:
    if not isinstance(user_input, dict) or not isinstance(
        blocks := user_input.get("content_blocks"), list
    ):
        return None
    excerpt = ""
    for block in blocks:
        if (
            isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(content := block.get("text"), str)
        ):
            for word in re.finditer(r"\S+", content):
                end = min(word.end(), word.start() + 161)
                excerpt = (excerpt + " " + content[word.start() : end]).lstrip()
                if len(excerpt) > 160:
                    return excerpt[:159].rstrip() + "…"
    return excerpt or None


def saved_progress(saved: CheckpointTuple, *, workflow: bool) -> dict[str, Any]:
    values = saved.checkpoint["channel_values"]
    stage = SAVED_STAGES.get(str(values.get("zeek_workflow_stage", "")))
    # These root channels schedule the next node. Never expose arbitrary graph keys or values.
    upcoming = {
        position for node, position in NEXT_POSITIONS.items() if "branch:to:" + node in values
    }
    if workflow:
        stage = "complete" if "workflow_output" in values else "workflow"
    elif stage != "complete" and len(upcoming) == 1:
        stage = upcoming.pop()
    saved_at: datetime | None
    try:
        saved_at = datetime.fromisoformat(saved.checkpoint["ts"])
        if saved_at.tzinfo is None:
            saved_at = None
    except (KeyError, TypeError, ValueError):
        saved_at = None
    cursor = values.get("verification_cursor")
    result: dict[str, Any] = {"saved_at": saved_at, "position": stage}
    if workflow:
        records = values.get("workflow_records")
        if isinstance(records, dict):
            names = sorted(
                {
                    item["node_id"]
                    for item in records.values()
                    if isinstance(item, dict)
                    and isinstance(item.get("node_id"), str)
                    and item["node_id"]
                }
            )
            result["recorded_node_count"] = len(names)
            result["recorded_nodes"] = [
                name if len(name) <= 160 else name[:159] + "…" for name in names[:4]
            ]
        return result
    if not isinstance(cursor, dict):
        return result
    attempt = cursor.get("recovery_round")
    if type(attempt) is int and attempt > 0:
        result["evidence_round"] = attempt
    paths: dict[str, None] = {}
    changed = cursor.get("changed_paths")
    for path in changed if isinstance(changed, list) else []:
        if isinstance(path, str):
            try:
                validate_snapshot_path(path)
            except ValueError:
                continue
            paths[path] = None
    result.update(changed_paths=list(paths)[:4], changed_path_count=len(paths))
    counts: Counter[str] = Counter()
    reports = cursor.get("reports")
    for entry in reports.values() if isinstance(reports, dict) else []:
        if not isinstance(entry, dict) or entry.get("required") is False:
            continue
        report = entry.get("report")
        items = report.get("acceptance_items") if isinstance(report, dict) else None
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict) and item.get("status") in ("passed", "blocked", "failed"):
                counts[item["status"]] += 1
    result["outcome_counts"] = dict(counts)
    return result
