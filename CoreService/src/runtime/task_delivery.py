"""Resolve delivery claims against task-owned, current execution records."""

import asyncio
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.domain.task_reports import DeliveryReport, validate_criteria
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.process_tables import processes
from zeekagent.persistence.transactions import Database

if TYPE_CHECKING:
    from zeekagent.runtime.file_tools import FileToolMiddleware


async def retained_evidence(
    parent: "FileToolMiddleware",
    task: AgentTask,
    process: Process,
    operation: Operation,
    snapshot: dict[str, Any],
) -> dict[str, Any] | None:
    from zeekagent.domain.serialization import content_digest
    from zeekagent.runtime.receipt_inputs import matching_inputs
    from zeekagent.runtime.validation_failures import environment_digest
    from zeekagent.runtime.verification_evidence import valid_snapshot_receipt

    action = operation.normalized_action
    epoch, argv = action.get("delegation_epoch"), action.get("argv")
    copy = await parent.copy()
    if (
        copy is None
        or isinstance(epoch, bool)
        or not isinstance(epoch, int)
        or not 0 < epoch < task.execution_epoch
        or not isinstance(argv, list)
        or not argv
        or not all(isinstance(item, str) for item in argv)
        or operation.execution_context != process.execution_context
        or process.execution_context.mode != "trusted_local"
        or process.execution_context.working_copy_id != copy.id
        or process.execution_context.environment_id is not None
        or process.execution_context.trusted_host_mcp
        or operation.target.get("root_path") != copy.root_path
        or action.get("capture_config_digest")
        != content_digest(
            {
                "task_id": task.id,
                "baseline_snapshot_id": task.baseline_snapshot_id,
                "view": "stable_baseline_and_owned_files",
            }
        )
        or action.get("verification_capture_config_digest") != snapshot["capture_config_digest"]
        or action.get("environment_digest")
        != await asyncio.to_thread(environment_digest, [str(arg) for arg in argv])
        or not isinstance(action.get("snapshot_digest"), str)
        or not valid_snapshot_receipt(
            process, operation.model_dump(mode="json"), str(action["snapshot_digest"])
        )
    ):
        return None
    proof = await matching_inputs(parent, operation, snapshot)
    return (
        {
            **proof,
            "source_epoch": epoch,
            "validated_epoch": task.execution_epoch,
            "candidate_digest": snapshot["digest"],
            "environment_digest": action["environment_digest"],
        }
        if proof
        else None
    )


async def validate_delivery(
    database: Database,
    task: AgentTask,
    result: dict[str, Any],
    *,
    parent: "FileToolMiddleware | None" = None,
) -> dict[str, Any]:
    """A ready claim is inspectable evidence, never automatic task acceptance."""
    try:
        report = validate_criteria(
            DeliveryReport.model_validate(result.get("structured_result")),
            task.contract.acceptance_criteria,
        )
        invocation_id = result.get("invocation_id")
        if task.invocation_id is None or invocation_id != task.invocation_id:
            raise ValueError("Delivery must belong to the task's current invocation.")
        rows = []
        if report.process_ids:
            async with database.engine.connect() as connection:
                rows = list(
                    (
                        await connection.execute(
                            select(processes.c.snapshot_json, operations.c.snapshot_json)
                            .join(operations, operations.c.id == processes.c.operation_id)
                            .where(processes.c.id.in_(report.process_ids))
                        )
                    ).all()
                )
        if len(rows) != len(report.process_ids):
            raise ValueError("Delivery referenced unavailable process evidence.")
        evidence = []
        snapshot = None
        for process_value, operation_value in rows:
            process = Process.model_validate(process_value)
            operation = Operation.model_validate(operation_value)
            action = operation.normalized_action
            reuse = None
            if action.get("delegation_epoch") != task.execution_epoch and parent is not None:
                from zeekagent.runtime.task_publication import freeze_delivery

                if snapshot is None:
                    snapshot = await freeze_delivery(parent, task)
                reuse = await retained_evidence(parent, task, process, operation, snapshot)
            if (
                (process.run_id, process.generation, process.invocation_id)
                != (task.run_id, task.generation, invocation_id)
                or action.get("delegation_task_id") != task.id
                or (operation.run_id, operation.generation, operation.invocation_id)
                != (task.run_id, task.generation, invocation_id)
                or (action.get("delegation_epoch") != task.execution_epoch and reuse is None)
                or action.get("tool") != "run_validation"
                or operation.status != "succeeded"
            ):
                raise ValueError("Delivery evidence belongs to another task or execution epoch.")
            receipt = process_receipt(operation.result, process, operation)
            if operation.result is None or any(
                receipt[field] != getattr(process, field)
                for field in (
                    "exit_code",
                    "termination_reason",
                    "stdout_artifact_id",
                    "stderr_artifact_id",
                )
            ):
                raise ValueError("Delivery process receipt disagrees with its recorded result.")
            if report.status == "ready" and (
                process.status != "exited"
                or process.exit_code != 0
                or process.termination_reason != "completed"
                or process.finished_at is None
            ):
                raise ValueError("Ready delivery cannot rely on an unsuccessful test process.")
            evidence.append(
                {
                    "process_id": process.id,
                    "snapshot_digest": action.get("snapshot_digest"),
                    "exit_code": receipt["exit_code"],
                    "stdout_artifact_id": process.stdout_artifact_id,
                    "stderr_artifact_id": process.stderr_artifact_id,
                    **({"reuse": reuse} if reuse is not None else {}),
                }
            )
        return {
            **result,
            "status": "succeeded" if report.status == "ready" else report.status,
            "summary": report.summary,
            "delivery": {
                "execution_epoch": task.execution_epoch,
                "criteria": [item.model_dump(mode="json") for item in report.criteria],
                "process_evidence": evidence,
                "findings": report.findings,
                "risks": report.risks,
                **(snapshot if snapshot is not None else {}),
            },
        }
    except (ValueError, KeyError) as error:
        return {**result, "status": "blocked", "summary": str(error)}
