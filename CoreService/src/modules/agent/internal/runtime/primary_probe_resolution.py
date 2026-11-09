"""Account for superseded probes without granting evidence or hiding unknown effects."""

import json
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.modules.agent.internal.runtime.primary_review_history import (
    has_reviewed_outcome,
    primary_review_history,
)
from zeekagent.modules.agent.internal.runtime.tool_observations import observed_calls
from zeekagent.modules.agent.internal.runtime.verification_reuse import reusable_processes
from zeekagent.modules.storage.api.operation_tables import operations
from zeekagent.modules.storage.api.process_tables import processes

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


def corrected_selector(before: Any, after: Any, index: Any) -> bool:
    """Only the failed interaction's selectors may change; every assertion stays exact."""
    if not isinstance(before, dict) or not isinstance(after, dict) or type(index) is not int:
        return False
    left, right = before.get("calls"), after.get("calls")
    if not isinstance(left, list) or not isinstance(right, list) or not 0 <= index < len(left):
        return False
    if len(left) != len(right) or any(
        before.get(key) != after.get(key)
        for key in before.keys() | after.keys()
        if key not in {"calls", "timeout_seconds"}
    ):
        return False
    if not all(isinstance(call, dict) for call in [*left, *right]):
        return False
    if left[index].get("tool") not in {
        "browser_click",
        "browser_fill_form",
        "browser_select_option",
        "browser_hover",
        "browser_press_key",
    } or not any(str(call.get("tool", "")).startswith("browser_verify_") for call in left):
        return False

    def selectors(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: "<selector>" if key == "target" else selectors(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [selectors(item) for item in value]
        return value

    return all(
        selectors(a) == selectors(b) if position == index else a == b
        for position, (a, b) in enumerate(zip(left, right, strict=True))
    )


async def resolve_primary_probes(
    parent: "FileToolMiddleware",
    messages: list[Any],
    snapshot: dict[str, Any],
    covered_paths: set[str],
) -> dict[str, dict[str, str]]:
    owner = {
        "run_id": parent.run.id,
        "generation": parent.run.generation,
        "invocation_id": parent.observer.invocation_id,
    }
    failures = {}
    for name, _, message in observed_calls(messages, owner):
        if name not in {"run_browser", "run_validation"}:
            continue
        try:
            result = json.loads(message.text)
        except ValueError:
            continue
        if (
            isinstance(result, dict)
            and isinstance(result.get("process_id"), str)
            and (result.get("exit_code") != 0 or result.get("termination_reason") != "completed")
        ):
            failures[result["process_id"]] = result
    if not failures:
        return {}
    copy = await parent.copy()
    if copy is None:
        return {}
    history = await primary_review_history(parent, snapshot)
    async with parent.journal.database.engine.connect() as connection:
        rows = (
            await connection.execute(
                select(processes.c.snapshot_json, operations.c.snapshot_json)
                .join(operations, operations.c.id == processes.c.operation_id)
                .where(
                    processes.c.run_id == parent.run.id,
                    processes.c.snapshot_json["generation"].as_integer() == parent.run.generation,
                    processes.c.snapshot_json["invocation_id"].as_string()
                    == parent.observer.invocation_id,
                    processes.c.status == "exited",
                    operations.c.status == "succeeded",
                )
            )
        ).all()
    records = {}
    for process_value, operation_value in rows:
        process, operation = (
            Process.model_validate(process_value),
            Operation.model_validate(operation_value),
        )
        action = operation.normalized_action
        if (
            (operation.run_id, operation.generation, operation.invocation_id)
            != (process.run_id, process.generation, process.invocation_id)
            or operation.status != "succeeded"
            or process.finished_at is None
            or process.termination_reason not in {"completed", "error"}
            or action.get("tool") != "run_validation"
            or process.execution_context.working_copy_id != copy.id
            or process.execution_context.mode != "trusted_local"
            or process.execution_context.trusted_host_mcp
            or process.execution_context.environment_id is not None
            or operation.target.get("root_path") != copy.root_path
        ):
            continue
        try:
            receipt = process_receipt(operation.result, process, operation)
        except ValueError:
            continue
        if any(
            receipt.get(key) != getattr(process, key) for key in ("exit_code", "termination_reason")
        ):
            continue
        if not receipt.get("before_snapshot_id") or receipt.get(
            "before_snapshot_id"
        ) != receipt.get("after_snapshot_id"):
            continue
        records[process.id] = (process, operation)
    resolved: dict[str, dict[str, str]] = {}
    replacements: dict[str, set[str]] = {}
    for identifier, result in failures.items():
        if identifier not in records:
            continue
        process, operation = records[identifier]
        assert process.finished_at is not None
        paths = operation.normalized_action.get("closed_input_paths")
        if (
            not isinstance(paths, list)
            or not paths
            or not all(isinstance(path, str) for path in paths)
            or not set(paths) <= covered_paths
        ):
            continue
        for review in reversed(list(history.values())):
            if (
                has_reviewed_outcome(review)
                and process.finished_at < datetime.fromisoformat(review["review_started_at"])
                and set(paths) <= set(review["report"].get("dependency_paths", []))
            ):
                resolved[identifier] = {
                    "kind": "independently_reviewed_history",
                    "invocation_id": review["invocation_id"],
                }
                break
        if identifier in resolved:
            continue
        for candidate_id, (candidate, rerun) in records.items():
            action, next_action = operation.normalized_action, rerun.normalized_action
            if (
                candidate.exit_code != 0
                or action.get("validation_backend") != "playwright_sdk"
                or next_action.get("validation_backend") != "playwright_sdk"
                or candidate.termination_reason != "completed"
                or candidate.started_at is None
                or candidate.started_at <= process.finished_at
                or any(
                    action.get(key) != next_action.get(key)
                    for key in (
                        "before_snapshot_id",
                        "capture_config_digest",
                        "closed_input_paths",
                        "environment_digest",
                    )
                )
                or not corrected_selector(
                    action.get("browser_scenario"),
                    next_action.get("browser_scenario"),
                    result.get("failed_call_index"),
                )
            ):
                continue
            replacements.setdefault(identifier, set()).add(candidate_id)
    candidates = (
        await reusable_processes(
            parent,
            snapshot,
            identifiers=frozenset(
                candidate for values in replacements.values() for candidate in values
            ),
        )
        if replacements
        else {}
    )
    for failed, choices in replacements.items():
        eligible = sorted(
            identifier
            for identifier in choices & candidates.keys()
            if isinstance(candidates[identifier].get("browser"), dict)
            and not candidates[identifier]["browser"].get("error")
            and candidates[identifier]["browser"].get("assertions", 0) > 0
        )
        if eligible:
            resolved[failed] = {"kind": "corrected_selector_rerun", "process_id": eligible[0]}
    return resolved
