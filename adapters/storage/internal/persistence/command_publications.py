"""Identify completed private commands whose live publication is still unresolved."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.domain.command_receipts import (
    command_publication_receipt,
    command_publication_rejection,
)
from zeekagent.domain.operations import Operation


async def pending_command_publications(connection: AsyncConnection, run_id: str) -> list[str]:
    values = list(
        await connection.scalars(
            select(operations.c.snapshot_json).where(
                operations.c.run_id == run_id,
                operations.c.snapshot_json["normalized_action"]["tool"]
                .as_string()
                .in_(["run_shell", "apply_command_changes"]),
            )
        )
    )
    records = [Operation.model_validate(value) for value in values]
    commands = [
        operation
        for operation in records
        if (
            operation.status == "succeeded"
            and operation.normalized_action.get("execution_scope") == "command_snapshot"
            and operation.normalized_action.get("write_paths")
            and isinstance(operation.result, dict)
            and type(operation.result.get("exit_code")) is int
            and operation.result.get("exit_code") == 0
            and operation.result.get("termination_reason") == "completed"
        )
    ]
    pending = []
    for command in commands:
        settled = False
        for publication in records:
            action = publication.normalized_action
            if (
                action.get("tool") != "apply_command_changes"
                or action.get("source_operation_id") != command.id
                or (publication.generation, publication.invocation_id)
                != (command.generation, command.invocation_id)
                or publication.execution_context != command.execution_context
                or publication.target.get("root_path") != command.target.get("root_path")
                or any(
                    action.get(key) != command.normalized_action.get(key)
                    for key in ("before_snapshot_id", "after_snapshot_id", "write_paths")
                )
            ):
                continue
            try:
                if publication.status == "succeeded":
                    command_publication_receipt(publication.result, publication)
                elif publication.status == "failed":
                    command_publication_rejection(publication.result, publication)
                else:
                    continue
                settled = True
                break
            except (ValueError, TypeError):
                continue
        if not settled:
            pending.append(command.id)
    return pending
