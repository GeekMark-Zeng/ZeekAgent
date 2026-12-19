"""Read only the saved verification fields that the checkpoint inspector displays."""

from collections.abc import Iterator
from typing import Any

from langgraph.checkpoint.base import CheckpointTuple

from zeekagent.domain.checkpoints import CheckpointCriterion, CheckpointDetails, CheckpointSection
from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.runs import Run


def verification_cursor(saved: CheckpointTuple, run: Run) -> dict[str, Any]:
    value = saved.checkpoint["channel_values"].get("verification_cursor")
    return value if isinstance(value, dict) and not run.workflow_version_id else {}


def recorded_paths(cursor: dict[str, Any]) -> list[str]:
    paths: dict[str, None] = {}
    changed = cursor.get("changed_paths")
    for path in changed if isinstance(changed, list) else []:
        if not isinstance(path, str):
            continue
        try:
            validate_snapshot_path(path)
        except ValueError:
            continue
        paths[path] = None
    return list(paths)


def recorded_verdicts(cursor: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    reports = cursor.get("reports")
    if not isinstance(reports, dict):
        return
    for check, entry in reports.items():
        if not isinstance(entry, dict) or entry.get("required") is False:
            continue
        report = entry.get("report")
        items = report.get("acceptance_items") if isinstance(report, dict) else None
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict) and item.get("status") in ("passed", "blocked", "failed"):
                yield check, item


def recorded_text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def checkpoint_section(
    saved: CheckpointTuple, run: Run, section: CheckpointSection, offset: int, limit: int
) -> CheckpointDetails:
    cursor = verification_cursor(saved, run)
    paths: list[str] = []
    items: list[CheckpointCriterion] = []
    if section == "paths":
        all_paths = recorded_paths(cursor)
        total = len(all_paths)
        paths = all_paths[offset : offset + limit]
    else:
        total = 0
        for check, item in recorded_verdicts(cursor):
            if item["status"] != section:
                continue
            if offset <= total < offset + limit:
                items.append(
                    CheckpointCriterion(
                        check=check,
                        requirement=recorded_text(item.get("requirement")),
                        evidence=recorded_text(item.get("evidence")),
                    )
                )
            total += 1
    return CheckpointDetails(
        session_id=run.session_id,
        source_run_id=run.id,
        checkpoint_id=saved.checkpoint["id"],
        section=section,
        total=total,
        next_offset=offset + limit if offset + limit < total else None,
        paths=paths,
        items=items,
    )
