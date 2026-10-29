"""Coalesce confirmed workspace effects without attributing candidate or external writes."""

from typing import Any

from zeekagent.domain.operations import Operation


def coalesce_files(effects: list[Operation], copy_id: str | None) -> list[dict[str, Any]]:
    """Only successful writes in the session's authoritative copy count as deliverables."""
    files: dict[str, dict[str, Any]] = {}
    published = {
        effect.normalized_action.get("publication_operation_id")
        for effect in effects
        if effect.normalized_action.get("tool") == "apply_publication_file"
        and effect.status == "succeeded"
    }
    for effect in sorted(effects, key=lambda item: (item.created_at, item.id)):
        if (
            effect.status != "succeeded"
            or not copy_id
            or effect.execution_context.working_copy_id != copy_id
            or effect.normalized_action.get("task_candidate") is True
            or effect.normalized_action.get("kind") == "external_file"
            or effect.id in published
        ):
            continue
        receipt = effect.result if isinstance(effect.result, dict) else {}
        changes = effect.normalized_action.get("changes", [])
        if not isinstance(changes, list):
            continue
        expanded: list[dict[str, Any]] = []
        for change in changes:
            if not isinstance(change, dict):
                continue
            old_path = change.get("old_path")
            if change.get("kind") == "rename" and isinstance(old_path, str):
                expanded.extend(
                    [
                        {
                            **change,
                            "path": old_path,
                            "after_state": None,
                            "after_artifact_id": None,
                        },
                        {**change, "before_state": None, "before_artifact_id": None},
                    ]
                )
            else:
                expanded.append(change)
        for change in expanded:
            path = change.get("path")
            if not isinstance(path, str):
                continue
            target = effect.target.get("path") == path
            previous = files.get(path)
            before = change.get("before_state")
            after = change.get("after_state")
            files[path] = {
                "path": path,
                "before_state": previous["before_state"] if previous else before,
                "after_state": after,
                "before_snapshot_id": previous["before_snapshot_id"]
                if previous
                else effect.normalized_action.get("before_snapshot_id"),
                "after_snapshot_id": effect.normalized_action.get("after_snapshot_id"),
                "before_artifact_id": previous["before_artifact_id"]
                if previous
                else None
                if before is None
                else receipt.get("before_file_artifact_id")
                if target
                else change.get("before_artifact_id"),
                "after_artifact_id": None
                if after is None
                else receipt.get("after_file_artifact_id")
                if target
                else change.get("after_artifact_id"),
                "continuous": previous["continuous"] and previous["after_state"] == before
                if previous
                else True,
            }
    result = []
    for value in files.values():
        before, after = value.pop("before_state"), value.pop("after_state")
        before = before if isinstance(before, dict) and before.get("kind") == "file" else None
        after = after if isinstance(after, dict) and after.get("kind") == "file" else None
        if before is None:
            value["before_artifact_id"] = None
        if after is None:
            value["after_artifact_id"] = None
        if before is None and after is None:
            continue
        if value["continuous"] and before == after:
            continue
        value["kind"] = "add" if before is None else "delete" if after is None else "modify"
        value["before_hash"] = before.get("digest") if isinstance(before, dict) else None
        value["after_hash"] = after.get("digest") if isinstance(after, dict) else None
        result.append(value)
    return sorted(result, key=lambda item: item["path"])
