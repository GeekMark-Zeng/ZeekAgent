"""Bind multi-file command publication receipts to their exact frozen effect."""

from pydantic import JsonValue

from zeekagent.domain.changes import ChangeFile
from zeekagent.domain.errors import ErrorCode
from zeekagent.domain.operations import Operation


def command_publication_fields(operation: Operation) -> dict[str, JsonValue]:
    action = operation.normalized_action
    if action.get("tool") != "apply_command_changes":
        raise ValueError("The operation does not publish scoped command files.")
    raw = action.get("changes")
    paths = action.get("write_paths")
    if not isinstance(raw, list) or not isinstance(paths, list):
        raise ValueError("The command publication has no frozen file scope.")
    changes = [ChangeFile.model_validate(item) for item in raw]
    actual = sorted(
        item.path
        for item in changes
        if not (item.after_state is not None and item.after_state.kind == "directory")
    )
    if len(set(actual)) != len(actual) or any(path not in paths for path in actual):
        raise ValueError("The command publication exceeds its frozen file scope.")
    for key in ("source_operation_id", "before_snapshot_id", "after_snapshot_id"):
        if not isinstance(action.get(key), str) or not action[key]:
            raise ValueError("The command publication is missing its source evidence.")
    return {
        "publication_operation_id": operation.id,
        "source_operation_id": action["source_operation_id"],
        "published_paths": [path for path in actual],
        "before_snapshot_id": action["before_snapshot_id"],
        "after_snapshot_id": action["after_snapshot_id"],
        "status": "succeeded",
    }


def command_publication_receipt(value: JsonValue, operation: Operation) -> dict[str, JsonValue]:
    fixed = command_publication_fields(operation)
    if value != fixed:
        raise ValueError("The command publication receipt differs from its frozen effect.")
    return fixed


def command_publication_rejection(value: JsonValue, operation: Operation) -> dict[str, JsonValue]:
    """A rejected, never-applied output settles publication without claiming success."""
    if not isinstance(value, dict):
        raise ValueError("The rejected publication requires its recorded reason.")
    error = value.get("error")
    if not isinstance(error, dict):
        raise ValueError("The rejected publication requires its recorded reason.")
    if (
        set(error) != {"code", "message", "status_code"}
        or not isinstance(error["code"], str)
        or error["code"] not in {ErrorCode.MERGE_CONFLICT, ErrorCode.PERMISSION_DENIED}
        or not isinstance(error["message"], str)
        or not error["message"]
        or type(error["status_code"]) is not int
        or error["status_code"] not in {403, 409}
    ):
        raise ValueError("The rejected publication reason is invalid.")
    expected = {
        **command_publication_fields(operation),
        "status": "rejected",
        "published_paths": [],
        "error": error,
    }
    if value != expected:
        raise ValueError("The rejected publication receipt differs from its frozen effect.")
    return value
