"""Resolve delivery claims against task-owned, current execution records."""

from typing import Any

from sqlalchemy import select

from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.developer_reports import DeveloperReport, validate_criteria
from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.process_tables import processes
from zeekagent.persistence.transactions import Database


async def validate_delivery(
    database: Database, task: AgentTask, result: dict[str, Any]
) -> dict[str, Any]:
    """A ready claim is inspectable evidence, never automatic task acceptance."""
    try:
        report = validate_criteria(
            DeveloperReport.model_validate(result.get("structured_result")),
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
        for process_value, operation_value in rows:
            process = Process.model_validate(process_value)
            operation = Operation.model_validate(operation_value)
            action = operation.normalized_action
            if (
                (process.run_id, process.generation, process.invocation_id)
                != (task.run_id, task.generation, invocation_id)
                or action.get("delegation_task_id") != task.id
                or action.get("delegation_epoch") != task.execution_epoch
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
            },
        }
    except (ValueError, KeyError) as error:
        return {**result, "status": "blocked", "summary": str(error)}
