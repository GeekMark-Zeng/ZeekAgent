"""Validate publication receipts against their frozen source and exact changed files."""

from typing import Any

from pydantic import JsonValue

from zeekagent.domain.changes import ChangeFile
from zeekagent.domain.command_receipts import command_publication_fields
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import content_digest


def publication_fields(operation: Operation) -> dict[str, JsonValue]:
    action = operation.normalized_action
    if action.get("tool") == "apply_command_changes":
        return command_publication_fields(operation)
    if action.get("tool") != "apply_task_changes":
        raise ValueError("The operation is not a controlled publication.")
    paths, changes = action.get("write_paths"), action.get("changes")
    if not isinstance(paths, list) or not isinstance(changes, list):
        raise ValueError("The publication is missing its frozen changes.")
    changed = [ChangeFile.model_validate(item) for item in changes]
    actual = [
        item.path
        for item in changed
        if item.after_state is None or item.after_state.kind != "directory"
    ]
    if len(actual) != len(set(actual)) or not set(actual) <= set(paths):
        raise ValueError("The publication exceeds the admitted file scope.")
    for key in ("source_task_id", "before_snapshot_id", "after_snapshot_id"):
        if not isinstance(action.get(key), str) or not action[key]:
            raise ValueError("The publication has no fixed source identity.")
    return {
        "publication_operation_id": operation.id,
        "source_task_id": action["source_task_id"],
        "published_paths": [path for path in sorted(actual)],
        "before_snapshot_id": action["before_snapshot_id"],
        "after_snapshot_id": action["after_snapshot_id"],
        "status": "succeeded",
    }


def publication_receipt(value: JsonValue, operation: Operation) -> dict[str, JsonValue]:
    expected = publication_fields(operation)
    if value != expected:
        raise ValueError("The saved receipt differs from the frozen publication.")
    return expected


def item_key(item: ChangeFile) -> str:
    return content_digest(
        {
            "path": item.path,
            "old_path": item.old_path,
            "before": item.before_state.model_dump(mode="json") if item.before_state else None,
            "after": item.after_state.model_dump(mode="json") if item.after_state else None,
        }
    )


def item_receipt(operation: Operation) -> dict[str, Any]:
    action = operation.normalized_action
    if action.get("tool") != "apply_publication_file":
        raise ValueError("The operation is not a publication item.")
    item = ChangeFile.model_validate(action.get("change"))
    if action.get("item_key") != item_key(item):
        raise ValueError("The publication item identity changed.")
    return {
        "operation_id": operation.id,
        "path": item.path,
        "status": "succeeded",
        "after_state": item.after_state.model_dump(mode="json") if item.after_state else None,
    }


def publication_request_digest(
    source: dict[str, Any], before: dict[str, Any], after: dict[str, Any], paths: list[str]
) -> str:
    return content_digest(
        {
            "source": source,
            "before": {"snapshot_id": before.get("snapshot_id"), "digest": before.get("digest")},
            "after": {"snapshot_id": after.get("snapshot_id"), "digest": after.get("digest")},
            "paths": [path for path in paths],
        }
    )
