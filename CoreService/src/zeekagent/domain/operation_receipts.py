"""Validate successful receipts against the exact frozen publication or repository request."""

from pydantic import JsonValue

from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.changes import ChangeFile
from zeekagent.domain.git_operations import GitJobPayload
from zeekagent.domain.jobs import GitJobResult, ShareJobResult
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.shares import SharePreview


def share_receipt(value: JsonValue, preview: SharePreview) -> ShareJobResult:
    result = ShareJobResult.model_validate(value)
    if result.visibility != preview.visibility:
        raise ValueError("The reconciled visibility differs from the frozen preview.")
    return result


def git_receipt(value: JsonValue, operation_id: str, payload: GitJobPayload) -> GitJobResult:
    result = GitJobResult.model_validate(value)
    expected_head = (
        payload.commit
        if payload.request.action == "commit"
        else payload.target.head
        if payload.request.action == "push"
        else payload.target.remote_head
    )
    if (
        result.operation_id != operation_id
        or result.branch != payload.request.branch
        or expected_head is None
        or result.head != expected_head
    ):
        raise ValueError("The reconciled Git result differs from the frozen operation.")
    return result


def applied_change_result(item: ChangeFile) -> dict[str, JsonValue]:
    return {
        "file_id": item.id,
        "status": "applied",
        "after_state": item.after_state.model_dump(mode="json") if item.after_state else None,
    }


def apply_receipt(value: JsonValue, item: ChangeFile) -> dict[str, JsonValue]:
    expected = applied_change_result(item)
    if canonical_json(value) != canonical_json(expected):
        raise ValueError("The reconciled file result differs from the frozen proposal.")
    return expected


def process_receipt(
    value: JsonValue, process: Process, operation: Operation
) -> dict[str, JsonValue]:
    if (
        process.operation_id != operation.id
        or process.run_id != operation.run_id
        or process.job_id != operation.job_id
        or process.generation != operation.generation
        or process.invocation_id != operation.invocation_id
        or process.execution_context != operation.execution_context
        or process.command_digest != operation.action_digest
    ):
        raise ValueError("The process identity differs from the frozen operation.")
    empty: dict[str, JsonValue] = {
        "process_id": process.id,
        "exit_code": None,
        "termination_reason": "unknown",
        "stdout_artifact_id": None,
        "stderr_artifact_id": None,
    }
    if value is None:
        return empty
    snapshots = {"before_snapshot_id", "after_snapshot_id"}
    if (
        not isinstance(value, dict)
        or not empty.keys() <= value.keys()
        or value.keys() - empty.keys() - snapshots
        or value["process_id"] != process.id
        or (value["exit_code"] is not None and type(value["exit_code"]) is not int)
        or value["termination_reason"]
        not in ("completed", "cancelled", "timeout", "budget", "error", "unknown")
    ):
        raise ValueError("The process receipt must identify the process and its observed result.")
    for field in ("stdout_artifact_id", "stderr_artifact_id"):
        identifier = value[field]
        if identifier is not None and (not isinstance(identifier, str) or not identifier):
            raise ValueError("Process output references must be artifact identifiers or null.")
    for field in snapshots & value.keys():
        identifier = value[field]
        if (
            not isinstance(identifier, str)
            or not identifier
            or identifier != operation.normalized_action.get(field)
        ):
            raise ValueError("The process snapshot reference differs from the frozen operation.")
    return value


def process_output_receipt(artifact: Artifact, process: Process, stream: str) -> None:
    if artifact.status != "ready":
        raise ValueError("The process output artifact is not ready.")
    origin = artifact.origin
    if origin.get("kind") == "upload":
        return
    if (
        origin.get("kind") != "process"
        or origin.get("process_id") != process.id
        or origin.get("run_id") != process.run_id
        or origin.get("stream", stream) != stream
        or artifact.filename != f"{process.id}-{stream}.log"
        or origin.get("complete") is not True
    ):
        raise ValueError("The output artifact is not the process's complete matching stream.")
