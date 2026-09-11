"""Bind copy-write observations to the frozen effect without inventing lost snapshots."""

from pydantic import JsonValue

from zeekagent.domain.changes import ChangeFile
from zeekagent.domain.file_tools import WRITE_TOOLS
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import canonical_json

SIDES = ("before", "after")
REFERENCES = ("snapshot_id", "manifest_artifact_id", "file_artifact_id")


def owns_file_snapshots(operation: Operation) -> bool:
    return (
        operation.run_id is not None
        and operation.execution_context.working_copy_id is not None
        and operation.normalized_action.get("kind") != "external_file"
        and operation.normalized_action.get("tool") in WRITE_TOOLS
    )


def file_changes(operation: Operation) -> list[ChangeFile]:
    values = operation.normalized_action.get("changes")
    if not isinstance(values, list) or not values:
        raise ValueError("The file operation has no frozen changes.")
    changes = [ChangeFile.model_validate(value) for value in values]
    if len({item.path for item in changes}) != len(changes):
        raise ValueError("The frozen file paths are ambiguous.")
    return changes


def file_result_fields(operation: Operation) -> dict[str, JsonValue]:
    changes = file_changes(operation)
    targets = [item for item in changes if item.path == operation.target.get("path")]
    if len(targets) != 1:
        raise ValueError("The frozen file target is missing.")
    after = targets[0].after_state
    result: dict[str, JsonValue] = {
        "operation_id": operation.id,
        "path": targets[0].path,
        "status": "succeeded",
        "digest": after.digest if after else None,
    }
    if operation.normalized_action.get("tool") == "delete_directory":
        result.update(
            before_tree_digest=operation.normalized_action["tree_digest"],
            deleted_entries=len(changes),
        )
    return result


def file_receipt(value: JsonValue, operation: Operation) -> dict[str, JsonValue]:
    fixed = file_result_fields(operation)
    keys = {f"{side}_{field}" for side in SIDES for field in REFERENCES}
    if (
        not isinstance(value, dict)
        or not (fixed.keys() | keys) <= value.keys()
        or value.keys() - fixed.keys() - keys - {"snapshot_status"}
        or canonical_json({key: value[key] for key in fixed}) != canonical_json(fixed)
    ):
        raise ValueError("The file receipt differs from the frozen effect.")
    status = value.get("snapshot_status", "complete")
    if status not in ("complete", "unavailable"):
        raise ValueError("The file snapshot status is invalid.")
    target = next(item for item in file_changes(operation) if item.path == operation.target["path"])
    missing = False
    for side in SIDES:
        identifier = value[f"{side}_snapshot_id"]
        if identifier is None:
            missing = True
            if status != "unavailable" or any(
                value[f"{side}_{field}"] is not None for field in REFERENCES
            ):
                raise ValueError("An unavailable snapshot must have null references.")
            continue
        if (
            not isinstance(identifier, str)
            or not identifier
            or identifier != operation.normalized_action.get(f"{side}_snapshot_id")
        ):
            raise ValueError("The snapshot identifier differs from the frozen operation.")
        manifest = value[f"{side}_manifest_artifact_id"]
        if not isinstance(manifest, str) or not manifest:
            raise ValueError("An available snapshot requires a manifest artifact.")
        state = target.before_state if side == "before" else target.after_state
        artifact = value[f"{side}_file_artifact_id"]
        if state is not None and state.kind == "file":
            if not isinstance(artifact, str) or not artifact:
                raise ValueError("An available file snapshot requires its file artifact.")
        elif artifact is not None:
            raise ValueError("An absent file or directory must not claim file bytes.")
    if status == "unavailable" and not missing:
        raise ValueError("The unavailable status must identify a missing snapshot side.")
    return value
