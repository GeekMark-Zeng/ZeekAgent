"""Project durable operation outcomes onto processes without using stale OS identifiers."""

from typing import Any

from sqlalchemy import select

from zeekagent.adapters.storage.internal.application.process_records import (
    process_event,
    save_process,
)
from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.run_repository import run_record, run_row
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.operation_receipts import process_output_receipt, process_receipt
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import utc_now


async def result_fields(
    transaction: Transaction, process: Process, operation: Operation
) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "status": "exited",
        "exit_code": None,
        "termination_reason": "unknown",
        "stdout_artifact_id": None,
        "stderr_artifact_id": None,
    }
    try:
        receipt = process_receipt(operation.result, process, operation)
    except ValueError:
        return fields
    for stream in ("stdout", "stderr"):
        identifier = receipt.get(stream + "_artifact_id")
        if identifier is None:
            continue
        value = await transaction.connection.scalar(
            select(artifacts.c.snapshot_json).where(artifacts.c.id == identifier)
        )
        if value is None:
            return fields
        try:
            process_output_receipt(Artifact.model_validate(value), process, stream)
        except ValueError:
            return fields
    return {
        **fields,
        "exit_code": receipt["exit_code"],
        "termination_reason": receipt["termination_reason"],
        "stdout_artifact_id": receipt["stdout_artifact_id"],
        "stderr_artifact_id": receipt["stderr_artifact_id"],
    }


async def settle_reviewed_process(transaction: Transaction, operation: Operation) -> None:
    if operation.status not in {"failed", "not_started"}:
        # Successful writes retain the receipt for the original execution to consume.
        return
    value = await transaction.connection.scalar(
        select(processes.c.snapshot_json).where(
            processes.c.operation_id == operation.id,
            processes.c.run_id == operation.run_id,
            processes.c.status == "recovery_required",
        )
    )
    if value is not None:
        process = Process.model_validate(value)
        if process.finished_at is not None:
            await recover_process(transaction, process, operation=operation)


async def recover_process(
    transaction: Transaction,
    current: Process,
    *,
    operation: Operation | None = None,
    attempt_id: str | None = None,
    reviewed_failures_only: bool = False,
) -> Process:
    if operation is None:
        value = await transaction.connection.scalar(
            select(operations.c.snapshot_json).where(operations.c.id == current.operation_id)
        )
        if value is None:
            return current
        operation = Operation.model_validate(value)
    if reviewed_failures_only and operation.status not in {"failed", "not_started"}:
        return current
    if (
        current.operation_id != operation.id
        or current.run_id != operation.run_id
        or current.generation != operation.generation
        or current.command_digest != operation.action_digest
        or current.execution_context != operation.execution_context
    ):
        return current
    if operation.status == "succeeded":
        fields = await result_fields(transaction, current, operation)
    elif operation.status in {"failed", "not_started"}:
        fields = {
            "status": "failed",
            "termination_reason": "cancelled" if current.status == "stopping" else "error",
        }
    else:
        fields = {"status": "recovery_required", "termination_reason": "unknown"}
    if (
        all(getattr(current, key) == value for key, value in fields.items())
        and current.finished_at is not None
    ):
        return current
    updated = await save_process(
        transaction, current, finished_at=current.finished_at or utc_now(), **fields
    )
    assert updated.run_id is not None
    owner = run_record(await run_row(transaction.connection, updated.run_id))
    await process_event(transaction, updated, owner, attempt_id)
    return updated
