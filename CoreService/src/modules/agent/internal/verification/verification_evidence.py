"""Validate process receipts and invalidate reports after relevant file changes."""

import asyncio
import json
from typing import Any

from pathspec import GitIgnoreSpec
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob, validate_snapshot_path
from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.domain.resources import Message
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import (
    VerificationCheck,
    VerificationReport,
    VerificationSettings,
    enforce_check_requirement,
)
from zeekagent.modules.agent.internal.delivery.snapshot_scopes import changed_paths_and_parents
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    enforce_behavior_coverage,
)
from zeekagent.modules.agent.internal.verification.browser_touch_evidence import bind_touch_receipts
from zeekagent.modules.agent.internal.verification.cli_transaction_evidence import command_evidence
from zeekagent.modules.agent.internal.verification.verification_audits import (
    ScopedAudit,
    observed_browser_reload,
)
from zeekagent.modules.contracts.api.snapshots import SnapshotWriter
from zeekagent.modules.execution.api.development_evidence import prior_evidence_runs
from zeekagent.modules.storage.api.execution_tables import invocations
from zeekagent.modules.storage.api.history_queries import message_view
from zeekagent.modules.storage.api.operation_tables import operations
from zeekagent.modules.storage.api.process_tables import processes
from zeekagent.modules.storage.api.report_receipts import ReportReceiptQueries
from zeekagent.modules.storage.api.run_tables import config_snapshots, runs
from zeekagent.modules.storage.api.transactions import Database
from zeekagent.modules.storage.api.verification_inputs import completed_child_tasks
from zeekagent.modules.storage.api.working_copy_tables import file_snapshots


async def accepted_child_invocations(
    connection: AsyncConnection, run_ids: set[str], development_id: str | None
) -> dict[str, AgentTask]:
    """Read acceptance and invocation identity together before offering child evidence."""
    if not development_id:
        return {}
    tasks = await completed_child_tasks(connection, run_ids, development_id)
    return {
        task.invocation_id: task
        for task in tasks
        if task.invocation_id
        and task.execution_epoch > 0
        and (
            task.managed_by == "coordinator"
            and task.status == "accepted"
            or task.managed_by == "verification"
            and task.status == "succeeded"
            and task.contract.purpose == "verification"
            and not task.contract.writable_paths
        )
    }


def accepted_child_receipt(task: AgentTask | None, process: Process, operation: Operation) -> bool:
    if task is None:
        return False
    action = operation.normalized_action
    return (
        action.get("tool") == "run_validation"
        and task.baseline_snapshot_id is not None
        and (
            action.get("capture_config_digest")
            == content_digest(
                {
                    "task_id": task.id,
                    "baseline_snapshot_id": task.baseline_snapshot_id,
                    "view": "stable_baseline_and_owned_files",
                }
            )
            or task.managed_by == "verification"
            and task.command_check is not None
            and isinstance(action.get("verification_capture_config_digest"), str)
            and action.get("capture_config_digest") == action["verification_capture_config_digest"]
        )
        and action.get("delegation_task_id") == task.id
        and (
            action.get("delegation_epoch") == task.execution_epoch
            or retained_delivery_epoch(task, process, operation)
        )
        and (process.run_id, process.generation, process.invocation_id)
        == (task.run_id, task.generation, task.invocation_id)
        and (operation.run_id, operation.generation, operation.invocation_id)
        == (task.run_id, task.generation, task.invocation_id)
    )


def retained_delivery_epoch(task: AgentTask, process: Process, operation: Operation) -> bool:
    """Use the service's current-delivery proof without rewriting an earlier operation."""
    delivery = task.result.get("delivery", {})
    if not isinstance(delivery, dict):
        return False
    for item in delivery.get("process_evidence", []):
        if not isinstance(item, dict) or item.get("process_id") != process.id:
            continue
        proof = item.get("reuse", {})
        return (
            isinstance(proof, dict)
            and proof.get("source_epoch") == operation.normalized_action.get("delegation_epoch")
            and proof.get("validated_epoch") == task.execution_epoch
            and proof.get("candidate_digest") == delivery.get("digest")
            and isinstance(delivery.get("digest"), str)
            and proof.get("source_snapshot_digest")
            == operation.normalized_action.get("snapshot_digest")
            and proof.get("environment_digest")
            == operation.normalized_action.get("environment_digest")
        )
    return False


def select_checks(
    settings: VerificationSettings,
    changed: list[str],
    *,
    requested: bool,
    source_inspection: bool = False,
) -> list[VerificationCheck]:
    checks = list(settings.checks)
    if settings.automatic and not checks and requested and not changed and source_inspection:
        return [
            VerificationCheck(
                name="acceptance",
                stage="review",
                instructions="Verify each assigned original requirement against the relevant "
                "content read from the fixed workspace snapshot. For each source-only result "
                "cite the observed paths and passages with evidence_kind=inspection. "
                "Keep any required behavior without execution evidence, and any source that "
                "cannot be inspected, blocked.",
            )
        ]
    if settings.automatic and not checks and (changed or requested):
        documentation_only = bool(changed) and all(
            path.endswith((".md", ".txt", ".rst")) for path in changed
        )
        checks.append(
            VerificationCheck(
                name="acceptance",
                stage="review",
                executor="worker",
                requires_process=not documentation_only,
                instructions="Independently assess the changed acceptance unit and its actual "
                "dependencies for actionable defects. Inspect existing focused test and validation "
                "receipts; reuse unchanged, sufficient evidence. Execute only missing relevant "
                "checks and cite real process IDs. Report concrete defects and missing evidence "
                "for required behavior; do not edit source files or repeat broad review of "
                "unchanged code. A faithful executed probe is evidence even without a duplicate "
                "persistent test; explicit user or project regression requirements still apply. "
                "Missing coverage or environment is blocked, never passed. Report locations and "
                "dependency paths. For user-facing changes, assess the intended visual and "
                "interaction outcome as well as code correctness: coherent presentation, readable "
                "layout, responsive behavior and essential state feedback. Use actual rendered "
                "evidence when available; test counts or DOM stubs do not prove appearance. "
                "Report material defects or missing visual evidence without requiring subjective "
                "restyling. Keep this one check bounded to the requested acceptance unit.",
            )
        )
    return [
        check
        for check in checks
        if check.enabled
        and (
            (requested and not changed)
            or any(GitIgnoreSpec.from_lines(check.paths).match_file(path) for path in changed)
        )
    ]


def invalidated(report: VerificationReport, changed: list[str]) -> bool:
    if not changed:
        return False
    dependencies = set(report.dependency_paths) | set(report.affected_paths)
    return not report.dependency_paths or not dependencies.isdisjoint(
        changed_paths_and_parents(changed)
    )


async def observed_dependencies(
    database: Database,
    session_id: str,
    invocation_id: str,
    *,
    evidence_artifact: tuple[str, str, int] | None = None,
    scoped_directories: set[str] | None = None,
) -> tuple[bool, list[str] | None]:
    async with database.engine.connect() as connection:
        values = list(
            (
                await connection.scalars(
                    message_view(session_id, invocation_id=invocation_id, role="tool")
                )
            ).all()
        )
    observed, broad, paths = False, False, set()
    artifact_ranges: list[tuple[int, int]] = []
    for value in values:
        for block in Message.model_validate(value).content_blocks:
            if (
                block.type != "tool_result"
                or not isinstance(block.data, dict)
                or block.data.get("status") != "success"
            ):
                continue
            if block.tool_name == "read_artifact" and evidence_artifact and block.text:
                try:
                    result = json.loads(block.text)
                except ValueError:
                    continue
                identifier, digest, size = evidence_artifact
                if (
                    isinstance(result, dict)
                    and result.get("artifact_id") == identifier
                    and result.get("digest") == digest
                    and result.get("total_chars") == size
                    and isinstance(result.get("offset"), int)
                    and 0 <= result["offset"] <= size
                    and isinstance(result.get("text"), str)
                ):
                    end = result["offset"] + len(result["text"])
                    if end <= size:
                        artifact_ranges.append((result["offset"], end))
            elif block.tool_name in {"run_validation", "run_browser"} and block.text:
                observed = True
                try:
                    result = json.loads(block.text)
                    process_identifier = (
                        result.get("process_id") if isinstance(result, dict) else None
                    )
                    async with database.engine.connect() as connection:
                        action = await connection.scalar(
                            select(operations.c.snapshot_json["normalized_action"])
                            .join(processes, processes.c.operation_id == operations.c.id)
                            .where(
                                processes.c.id == process_identifier,
                                processes.c.snapshot_json["invocation_id"].as_string()
                                == invocation_id,
                                operations.c.status == "succeeded",
                            )
                        )
                    declared = (
                        action.get("closed_input_paths") if isinstance(action, dict) else None
                    )
                    if (
                        isinstance(declared, list)
                        and declared
                        and all(isinstance(p, str) for p in declared)
                    ):
                        paths.update(declared)
                    else:
                        broad = True
                except ValueError:
                    broad = True
            elif block.tool_name == "list_directory" and scoped_directories is not None:
                observed = True
                try:
                    result = json.loads(block.text or "")
                    path = result.get("path") if isinstance(result, dict) else None
                    if not isinstance(path, str):
                        raise ValueError("The directory scope is not available.")
                    path = validate_snapshot_path(path)
                    paths.add(path)
                    scoped_directories.add(path)
                except ValueError:
                    broad = True
            elif block.tool_name in {
                "list_directory",
                "search_files",
                "search_content",
                "git_status",
                "git_diff",
                "git_log",
                "run_shell",
            }:
                observed, broad = True, True
            elif block.tool_name == "read_file" and block.text:
                try:
                    result = json.loads(block.text)
                except ValueError:
                    continue
                if isinstance(result, dict) and isinstance(result.get("path"), str):
                    observed = True
                    paths.add(result["path"])
    covered = 0
    for start, end in sorted(artifact_ranges):
        if start > covered:
            break
        covered = max(covered, end)
    if evidence_artifact and covered == evidence_artifact[2]:
        observed, broad = True, True
    return observed, None if broad else sorted(paths)


async def validate_receipts(
    database: Database,
    report: VerificationReport,
    check: VerificationCheck,
    *,
    run_id: str,
    generation: int,
    invocation_id: str,
    reusable_process_ids: frozenset[str] = frozenset(),
    expected_snapshot_digest: str | None = None,
    expected_capture_config_digest: str | None = None,
    reusable_process_snapshots: dict[str, str] | None = None,
    snapshot_store: SnapshotWriter | None = None,
    browser_audits: tuple[ScopedAudit, ...] = (),
    command_entry: str | None = None,
) -> tuple[VerificationReport, list[dict[str, Any]]]:
    report = enforce_check_requirement(check, report)
    if not report.process_ids:
        if report.status == "passed" and (check.requires_process or browser_audits):
            report = report.model_copy(
                update={
                    "status": "blocked",
                    "summary": "This check requires an actual managed process receipt.",
                }
            )
        return enforce_behavior_coverage(report, check, {}), []
    async with database.engine.connect() as connection:
        values = (
            list(
                (
                    await connection.scalars(
                        select(processes.c.snapshot_json).where(
                            processes.c.id.in_(report.process_ids)
                        )
                    )
                ).all()
            )
            if report.process_ids
            else []
        )
        records = [Process.model_validate(value) for value in values]
        operation_values = (
            list(
                (
                    await connection.scalars(
                        select(operations.c.snapshot_json).where(
                            operations.c.id.in_([record.operation_id for record in records])
                        )
                    )
                ).all()
            )
            if records
            else []
        )
        by_operation = {item["id"]: item for item in operation_values}
        command_assertions = {
            ref.process_id
            for item in report.acceptance_items
            if item.scenario is not None and item.status == "passed"
            for ref in item.scenario.assertions
            if ref.test_path is not None
        }
        unscoped = [
            by_operation[record.operation_id]["normalized_action"]
            for record in records
            if record.id in command_assertions
            and record.operation_id in by_operation
            and by_operation[record.operation_id]["normalized_action"].get("closed_input_paths")
            is None
        ]
        if unscoped:
            identifiers = [action.get("before_snapshot_id") for action in unscoped]
            manifests: dict[str, Any] = {
                identifier: manifest
                for identifier, manifest in (
                    await connection.execute(
                        select(
                            file_snapshots.c.id, file_snapshots.c.snapshot_json["manifest"]
                        ).where(file_snapshots.c.id.in_(identifiers))
                    )
                ).all()
            }
        development_id = await connection.scalar(
            select(config_snapshots.c.snapshot_json["development_id"].as_string())
            .join(runs, runs.c.config_snapshot_id == config_snapshots.c.id)
            .where(runs.c.id == run_id)
        )
        children = await accepted_child_invocations(
            connection, {record.run_id for record in records if record.run_id}, development_id
        )
        main_invocations = set(
            await connection.scalars(
                select(invocations.c.id).where(
                    invocations.c.id.in_([record.invocation_id for record in records]),
                    invocations.c.snapshot_json["kind"].as_string() == "main_agent",
                )
            )
        )
        owned: set[str] = set()
        for record in records:
            value = by_operation.get(record.operation_id)
            try:
                operation = Operation.model_validate(value)
            except ValueError:
                continue
            if (operation.run_id, operation.generation, operation.invocation_id) != (
                record.run_id,
                record.generation,
                record.invocation_id,
            ):
                continue
            if record.invocation_id == invocation_id or (
                record.id in reusable_process_ids
                and (
                    record.invocation_id in main_invocations
                    or accepted_child_receipt(
                        children.get(record.invocation_id or ""), record, operation
                    )
                    and expected_capture_config_digest is not None
                    and operation.normalized_action.get("verification_capture_config_digest")
                    == expected_capture_config_digest
                )
            ):
                owned.add(record.id)
        compatible: set[str] = set()
        prior_by_context: dict[str, dict[str, dict[str, Any]]] = {}
        for record in records:
            if (
                record.id not in reusable_process_ids
                or record.id not in owned
                or record.run_id == run_id
            ):
                continue
            context_key = content_digest(record.execution_context.model_dump(mode="json"))
            if context_key not in prior_by_context:
                prior_by_context[context_key] = await prior_evidence_runs(
                    connection, run_id, record.execution_context
                )
            previous = prior_by_context[context_key]
            source = previous.get(record.run_id or "")
            if (
                source is None
                or source["generation"] != record.generation
                or expected_snapshot_digest is None
            ):
                continue
            value = by_operation.get(record.operation_id)
            try:
                operation = Operation.model_validate(value)
                receipt = process_receipt(operation.result, record, operation)
            except (ValueError, KeyError, TypeError):
                continue
            identifiers = [receipt.get("before_snapshot_id"), receipt.get("after_snapshot_id")]
            if operation.status != "succeeded" or any(
                not isinstance(item, str) for item in identifiers
            ):
                continue
            snapshots = list(
                await connection.scalars(
                    select(file_snapshots.c.snapshot_json).where(
                        file_snapshots.c.id.in_(identifiers),
                        file_snapshots.c.workspace_id == source["workspace_id"],
                    )
                )
            )
            if len(snapshots) == len(set(identifiers)) and all(
                value["manifest"]["digest"]
                == (reusable_process_snapshots or {}).get(record.id, expected_snapshot_digest)
                for value in snapshots
            ):
                compatible.add(record.id)
    valid = len(records) == len(set(report.process_ids)) and all(
        record.id in owned
        and ((record.run_id, record.generation) == (run_id, generation) or record.id in compatible)
        for record in records
    )
    snapshots_valid = all(
        valid_snapshot_receipt(
            record,
            by_operation.get(record.operation_id),
            (reusable_process_snapshots or {}).get(record.id, expected_snapshot_digest),
        )
        for record in records
    )
    if unscoped:
        input_cache: dict[str, list[str]] = {}
        for action in unscoped:
            identifier = action.get("before_snapshot_id")
            action["closed_input_paths"] = []
            if (
                not valid
                or not snapshots_valid
                or snapshot_store is None
                or identifier not in manifests
            ):
                continue
            if identifier not in input_cache:
                try:
                    manifest = await asyncio.to_thread(
                        snapshot_store.read_manifest,
                        SnapshotBlob.model_validate(manifests[identifier]),
                    )
                except (OSError, ValueError, ServiceError):
                    continue
                input_cache[identifier] = [entry.path for entry in manifest.files]
            action["closed_input_paths"] = input_cache[identifier]
    reason = None
    if not valid:
        reason = "The report referenced unavailable or unowned process evidence."
    elif not snapshots_valid:
        valid = False
        reason = "The validation receipt does not match the fixed verification input."
    elif report.status == "passed" and check.requires_process and not records:
        reason = "This check requires an actual managed process receipt."
    elif report.status == "passed" and any(
        record.status != "exited"
        or record.exit_code != 0
        or record.termination_reason != "completed"
        for record in records
    ):
        reason = "The reported success is not supported by the cited process results."
    elif (
        report.status == "passed"
        and check.requires_process
        and records
        and all(
            by_operation[record.operation_id].get("normalized_action", {}).get("validation_backend")
            in {"playwright_mcp", "playwright_sdk"}
            and not by_operation[record.operation_id]["normalized_action"].get("browser_assertions")
            for record in records
        )
    ):
        reason = (
            "Browser observations alone cannot satisfy a required executed check; "
            "cite actual assertions."
        )
    if reason:
        report = report.model_copy(update={"status": "blocked", "summary": reason})
    actions = {
        record.id: by_operation[record.operation_id]["normalized_action"]
        for record in records
        if valid
        and record.status == "exited"
        and record.exit_code == 0
        and record.termination_reason == "completed"
    }
    queries = ReportReceiptQueries(database, run_id)
    rejected = await bind_touch_receipts(queries, snapshot_store, records, actions)
    if rejected and report.status == "passed":
        report = report.model_copy(
            update={
                "status": "blocked",
                "user_answer": None,
                "summary": "Missing or invalid native touch receipt. Use a complete paired "
                "Chromium run on the current snapshot and cite the observed result.",
            }
        )
    if report.status == "passed" and browser_audits:
        for audit in browser_audits:
            entry = audit.browser_entry
            if entry is not None and not any(
                observed_browser_reload(actions[identifier], entry)
                for item in report.acceptance_items
                if audit.matches(item)
                for identifier in item.process_ids
                if identifier in actions
            ):
                report = report.model_copy(
                    update={
                        "status": "blocked",
                        "user_answer": None,
                        "summary": f"Observe the saved state and the state after reload on {entry} "
                        "using two assertions in one owned browser receipt.",
                    }
                )
                break
    report, witnesses = await command_evidence(
        queries,
        snapshot_store,
        command_entry,
        report,
        records,
        actions,
    )
    report = enforce_behavior_coverage(
        report, check, actions, cli_witnesses=witnesses, command_entry=command_entry
    )
    return report, [
        {
            "process_id": record.id,
            "exit_code": record.exit_code,
            "status": record.status,
            "termination_reason": record.termination_reason,
            "execution_origin": "verification"
            if (record.run_id, record.generation, record.invocation_id)
            == (run_id, generation, invocation_id)
            else "reused",
            "stdout_artifact_id": record.stdout_artifact_id,
            "stderr_artifact_id": record.stderr_artifact_id,
        }
        for record in records
        if valid and record.id not in rejected
    ]


def valid_snapshot_receipt(
    process: Process, value: dict[str, Any] | None, expected_digest: str | None
) -> bool:
    if value is None or value.get("normalized_action", {}).get("tool") != "run_validation":
        return True
    try:
        operation = Operation.model_validate(value)
        action = operation.normalized_action
        receipt = process_receipt(operation.result, process, operation)
        snapshot_id = action.get("before_snapshot_id")
        return (
            operation.status == "succeeded"
            and action.get("execution_scope") == "readonly_snapshot"
            and expected_digest is not None
            and action.get("snapshot_digest") == expected_digest
            and isinstance(snapshot_id, str)
            and bool(snapshot_id)
            and snapshot_id == action.get("after_snapshot_id")
            and snapshot_id == receipt.get("before_snapshot_id")
            and snapshot_id == receipt.get("after_snapshot_id")
            and receipt["exit_code"] == process.exit_code
            and receipt["termination_reason"] == process.termination_reason
        )
    except (ValueError, KeyError, TypeError):
        return False
