"""Keep repaired validation failures as history without treating them as passing proof."""

from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import canonical_json


def successful(process: Process) -> bool:
    return (
        process.status == "exited"
        and process.exit_code == 0
        and process.termination_reason == "completed"
        and process.finished_at is not None
    )


def check_identity(process: Process, operation: Operation) -> str | None:
    action = operation.normalized_action
    argv, arguments = action.get("argv"), action.get("arguments")
    fields = (
        "environment_digest",
        "capture_config_digest",
        "verification_capture_config_digest",
    )
    if (
        not isinstance(argv, list)
        or not argv
        or not all(isinstance(arg, str) for arg in argv)
        or not isinstance(arguments, dict)
        or any(not isinstance(action.get(field), str) or not action[field] for field in fields)
        or action.get("execution_scope") != "readonly_snapshot"
        or not isinstance(action.get("closed_input_paths"), list)
    ):
        return None
    return canonical_json(
        {
            "argv": argv,
            "arguments": arguments,
            "context": process.execution_context.model_dump(mode="json"),
            **{field: action[field] for field in fields},
            "closed_input_paths": action["closed_input_paths"],
        }
    )


def superseding_success(
    process: Process, operation: Operation, records: list[tuple[Process, Operation]]
) -> tuple[Process, Operation] | None:
    """Require a sequential rerun of the same check; unknown results never qualify."""
    identity = check_identity(process, operation)
    if (
        identity is None
        or process.status != "exited"
        or process.exit_code in {None, 0}
        or process.termination_reason != "completed"
        or process.finished_at is None
    ):
        return None
    matching = [
        (candidate, source)
        for candidate, source in records
        if candidate.finished_at is not None and check_identity(candidate, source) == identity
    ]
    latest, source = max(
        matching,
        key=lambda item: item[0].finished_at.timestamp() if item[0].finished_at else 0,
    )
    if (
        not successful(latest)
        or latest.started_at is None
        or latest.finished_at is None
        or latest.started_at < process.finished_at
        or latest.finished_at <= process.finished_at
    ):
        return None
    return latest, source
