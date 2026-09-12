"""Bind external regular-file receipts to their frozen operation and evidence gaps."""

from pydantic import JsonValue, TypeAdapter

from zeekagent.domain.operations import Digest, Operation
from zeekagent.domain.serialization import canonical_json


def external_file_receipt(value: JsonValue, operation: Operation) -> dict[str, JsonValue]:
    fixed = {
        "status": "succeeded",
        "path": operation.target["path"],
        "root_path": operation.target["root"],
        "operation_id": operation.id,
    }
    fields = {*fixed, "digest", "before_file_artifact_id", "after_file_artifact_id"}
    if (
        not isinstance(value, dict)
        or not fields <= value.keys()
        or value.keys() - fields - {"artifact_status"}
        or any(canonical_json(value[key]) != canonical_json(item) for key, item in fixed.items())
    ):
        raise ValueError("The receipt must identify the frozen external file effect.")
    tool = operation.normalized_action.get("tool")
    arguments = operation.normalized_action.get("arguments")
    if tool not in {"write_file", "edit_file", "delete_file"} or not isinstance(arguments, dict):
        raise ValueError("The external file operation is unsupported.")
    if tool == "delete_file":
        if value["digest"] is not None:
            raise ValueError("A deleted file has no resulting digest.")
    else:
        TypeAdapter(Digest).validate_python(value["digest"], strict=True)
    required = {
        "before": arguments.get("expected_digest") is not None,
        "after": tool != "delete_file",
    }
    missing = False
    for side, exists in required.items():
        identifier = value[f"{side}_file_artifact_id"]
        if identifier is not None and (
            not isinstance(identifier, str) or not identifier or not exists
        ):
            raise ValueError("The evidence reference does not match an existing file side.")
        missing |= exists and identifier is None
    status = value.get("artifact_status", "complete")
    if status not in ("complete", "unavailable") or (status == "unavailable") != missing:
        raise ValueError("Missing file evidence must be declared explicitly.")
    return value
