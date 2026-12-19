"""Validate incremental check reports using the same evidence rules as final verification."""

import asyncio
from typing import TYPE_CHECKING, Any

from sqlalchemy import or_, select

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.validation_failures import environment_digest
from zeekagent.adapters.engines.langgraph.verification.verification_delta import (
    parse_review_context,
    review_evidence,
)
from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    observed_dependencies,
    validate_receipts,
)
from zeekagent.adapters.storage.api.agent_task_lease_tables import agent_task_leases
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.execution_tables import invocations
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.module_pipeline import ModuleVerificationScope
from zeekagent.domain.module_pipeline_state import ModuleCheckRecord
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.domain.verification import VerificationReport, enforce_check_requirement

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def blocked_report(message: str) -> VerificationReport:
    return VerificationReport(
        status="blocked",
        summary=message[:32768] or "Check evidence is unavailable.",
        findings=[],
        affected_paths=[],
        dependency_paths=[],
        process_ids=[],
    )


async def _settled_source(
    tools: "FileToolMiddleware", record: ModuleCheckRecord, operation: Operation, process: Process
) -> bool:
    """A retained receipt never gives a cancelled or obsolete worker another execution lease."""
    task_id = operation.normalized_action.get("delegation_task_id")
    if not isinstance(task_id, str) or not task_id:
        return False
    async with tools.journal.database.engine.connect() as connection:
        value = await connection.scalar(
            select(agent_tasks.c.snapshot_json).where(
                agent_tasks.c.id == task_id,
                agent_tasks.c.development_id == tools.configuration.development_id,
            )
        )
        if value is None:
            return False
        task = AgentTask.model_validate(value)
        if (
            task.managed_by != "verification"
            or task.contract.result_format != "verification"
            or task.contract.writable_paths
            or task.baseline_snapshot_id != record.snapshot.get("snapshot_id")
            or task.status in {"queued", "running", "cancelling", "unknown"}
            or (task.run_id, task.generation, task.invocation_id)
            != (process.run_id, process.generation, process.invocation_id)
            or operation.normalized_action.get("delegation_epoch") != task.execution_epoch
        ):
            return False
        lease = await connection.scalar(
            select(agent_task_leases.c.owner).where(agent_task_leases.c.task_id == task.id)
        )
        invocation = await connection.scalar(
            select(invocations.c.snapshot_json).where(invocations.c.id == task.invocation_id)
        )
        if (
            lease is not None
            or not invocation
            or invocation.get("run_id") != task.run_id
            or invocation.get("generation") != task.generation
            or invocation.get("kind") not in {"subagent", "command_check"}
            or invocation.get("status") not in {"succeeded", "failed", "cancelled"}
        ):
            return False
        effects = list(
            await connection.scalars(
                select(operations.c.snapshot_json).where(
                    or_(
                        operations.c.snapshot_json["normalized_action"][
                            "delegation_task_id"
                        ].as_string()
                        == task.id,
                        operations.c.snapshot_json["invocation_id"].as_string()
                        == task.invocation_id,
                    )
                )
            )
        )
        if any(effect.get("status") in {"running", "unknown"} for effect in effects):
            return False
        process_values = await connection.scalars(
            select(processes.c.snapshot_json).where(
                processes.c.operation_id.in_([effect["id"] for effect in effects])
            )
        )
        return all(
            value.get("status") in {"exited", "failed"}
            and value.get("termination_reason") != "unknown"
            for value in process_values
        )


async def _retained_groups(
    tools: "FileToolMiddleware", record: ModuleCheckRecord, identifiers: set[str]
) -> dict[tuple[str, int, str], list[str]] | None:
    if not identifiers:
        return {}
    copy = await tools.copy()
    if copy is None:
        return None
    _, policy = await PipelineSnapshots(tools).capture_configuration(copy.workspace_id)
    async with tools.journal.database.engine.connect() as connection:
        rows = (
            await connection.execute(
                select(processes.c.snapshot_json, operations.c.snapshot_json)
                .join(operations, operations.c.id == processes.c.operation_id)
                .where(processes.c.id.in_(identifiers))
            )
        ).all()
    if len(rows) != len(identifiers):
        return None
    groups: dict[tuple[str, int, str], list[str]] = {}
    for process_value, operation_value in rows:
        try:
            process = Process.model_validate(process_value)
            operation = Operation.model_validate(operation_value)
        except ValueError:
            return None
        action = operation.normalized_action
        argv = action.get("argv")
        if (
            process.run_id is None
            or process.generation is None
            or process.invocation_id is None
            or (process.run_id, process.generation, process.invocation_id)
            != (operation.run_id, operation.generation, operation.invocation_id)
            or action.get("tool") != "run_validation"
            or action.get("execution_scope") != "readonly_snapshot"
            or action.get("verification_capture_config_digest") != policy
            or operation.status != "succeeded"
            or process.status != "exited"
            or process.exit_code != 0
            or process.termination_reason != "completed"
            or process.finished_at is None
            or not isinstance(argv, list)
            or not argv
            or not all(isinstance(argument, str) for argument in argv)
        ):
            return None
        if action.get("environment_digest") != await asyncio.to_thread(
            environment_digest, [str(argument) for argument in argv]
        ) or not await _settled_source(tools, record, operation, process):
            return None
        groups.setdefault((process.run_id, process.generation, process.invocation_id), []).append(
            process.id
        )
    return groups


async def _validate_check_receipts(
    tools: "FileToolMiddleware",
    scope: ModuleVerificationScope,
    record: ModuleCheckRecord,
    task: AgentTask,
    report: VerificationReport,
) -> tuple[VerificationReport, list[dict[str, Any]]]:
    retained = set(record.retained_process_ids) & set(report.process_ids)
    groups = await _retained_groups(tools, record, retained)
    if groups is None:
        return blocked_report("Retained verification evidence is no longer safely reusable."), []
    assert task.invocation_id is not None
    fresh = [identifier for identifier in report.process_ids if identifier not in retained]
    if fresh:
        groups.setdefault((task.run_id, task.generation, task.invocation_id), []).extend(fresh)
    receipts = []
    # Each segment has its own executor identity. Process coverage applies to their union.
    segment_check = scope.check.model_copy(update={"requires_process": False})
    for (run_id, generation, invocation_id), identifiers in groups.items():
        from zeekagent.adapters.engines.langgraph.agent.internal.delivery.receipt_inputs import (
            process_input_digests,
        )

        validated, observed = await validate_receipts(
            tools.journal.database,
            report.model_copy(update={"process_ids": identifiers}),
            segment_check,
            run_id=run_id,
            generation=generation,
            invocation_id=invocation_id,
            expected_snapshot_digest=record.snapshot["digest"],
            expected_capture_config_digest=record.snapshot["capture_config_digest"],
            reusable_process_snapshots=await process_input_digests(
                tools, record.snapshot, identifiers
            ),
            snapshot_store=tools.mutations.writes.store if tools.mutations else None,
        )
        if validated.status == "blocked" and report.status != "blocked":
            return validated, []
        receipts.extend(observed)
    if report.status == "passed" and scope.check.requires_process and not receipts:
        return blocked_report("This check requires an actual managed process receipt."), []
    return report, receipts


async def collect_check(
    tools: "FileToolMiddleware",
    scope: ModuleVerificationScope,
    record: ModuleCheckRecord,
    task: AgentTask,
) -> tuple[VerificationReport, list[dict[str, Any]]]:
    if task.status not in {"succeeded", "accepted"} or not task.invocation_id:
        return blocked_report(str(task.result.get("summary", "The check did not complete."))), []
    try:
        report = VerificationReport.model_validate(task.result.get("structured_result"))
    except ValueError:
        return blocked_report(
            "The verifier did not deliver a valid report; retain its evidence."
        ), []
    report = enforce_check_requirement(scope.check, report)
    report, receipts = await _validate_check_receipts(tools, scope, record, task, report)
    from zeekagent.adapters.engines.langgraph.verification.regression_receipts import (
        validate_regression_coverage,
    )

    report = await validate_regression_coverage(
        tools,
        report,
        scope.check,
        parse_review_context(task.contract.context, module=True),
        record.snapshot,
        receipts,
    )
    inline_paths, artifact = review_evidence(
        parse_review_context(task.contract.context, module=True), record.snapshot
    )
    observed, paths = await observed_dependencies(
        tools.journal.database,
        tools.run.session_id,
        task.invocation_id,
        evidence_artifact=artifact,
    )
    if inline_paths:
        observed = True
        if paths is not None:
            paths = sorted(set(paths) | set(inline_paths))
    if report.status in {"passed", "failed"} and not observed and not receipts:
        report = blocked_report("No direct source or process evidence supports this check.")
    declared = record.snapshot.get("input_paths")
    dependencies = set(report.dependency_paths) | set(paths or [])
    if declared is not None and not dependencies <= set(declared):
        report = blocked_report("The report cites inputs outside its fixed verification scope.")
    return report, receipts


async def environment_matches(tools: "FileToolMiddleware", record: ModuleCheckRecord) -> bool:
    """Environment changes invalidate receipts even when projected source bytes match."""
    if record.report is None or not record.report.process_ids:
        return True
    async with tools.journal.database.engine.connect() as connection:
        rows = (
            await connection.execute(
                select(processes.c.id, operations.c.snapshot_json)
                .join(operations, operations.c.id == processes.c.operation_id)
                .where(processes.c.id.in_(record.report.process_ids))
            )
        ).all()
    if len(rows) != len(set(record.report.process_ids)):
        return False
    for _, value in rows:
        action = value.get("normalized_action", {})
        argv = action.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(v, str) for v in argv):
            return False
        if action.get("environment_digest") != await asyncio.to_thread(environment_digest, argv):
            return False
    return True
