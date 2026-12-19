"""Verify publication recovery against its isolated command and retained snapshots."""

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.internal.application.file_receipts import (
    PreparedFileReceipt,
    prepare_owned_snapshot,
    validate_snapshot_state,
)
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.domain.command_receipts import command_publication_receipt
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import content_digest


async def prepare_command_publication_receipt(
    service: ArtifactService, operation: Operation, result: JsonValue
) -> tuple[PreparedFileReceipt, Operation]:
    prepared = PreparedFileReceipt(command_publication_receipt(result, operation))
    action = operation.normalized_action
    workspace_id = operation.target.get("workspace_id")
    if not isinstance(workspace_id, str) or not workspace_id:
        raise ValueError("The command publication has no workspace identity.")
    async with service.database.engine.connect() as connection:
        value = await connection.scalar(
            select(operations.c.snapshot_json).where(
                operations.c.id == action["source_operation_id"]
            )
        )
    source = Operation.model_validate(value)
    if (
        source.status != "succeeded"
        or source.normalized_action.get("tool") != "run_shell"
        or source.normalized_action.get("execution_scope") != "command_snapshot"
        or (source.run_id, source.generation, source.invocation_id)
        != (operation.run_id, operation.generation, operation.invocation_id)
        or source.execution_context != operation.execution_context
        or source.target.get("root_path") != operation.target.get("root_path")
        or source.normalized_action.get("write_paths") != action["write_paths"]
        or not isinstance(source.result, dict)
        or type(source.result.get("exit_code")) is not int
        or source.result.get("exit_code") != 0
        or source.result.get("termination_reason") != "completed"
    ):
        raise ValueError("The publication does not match its successful source command.")
    for bound in (operation, source):
        if bound.action_digest != content_digest(
            {
                "action": bound.normalized_action,
                "target": bound.target,
                "execution_context": bound.execution_context.model_dump(mode="json"),
            }
        ):
            raise ValueError("The saved command effect binding changed.")
    for side in ("before", "after"):
        identifier = action[side + "_snapshot_id"]
        if (
            source.normalized_action.get(side + "_snapshot_id") != identifier
            or source.result.get(side + "_snapshot_id") != identifier
        ):
            raise ValueError("The publication snapshot differs from its command receipt.")
        assert isinstance(identifier, str)
        manifest = await prepare_owned_snapshot(
            service, operation, prepared, identifier, workspace_id
        )
        saved = prepared.snapshots[identifier]["snapshot_json"]
        if not isinstance(saved, dict):
            raise ValueError("The publication snapshot metadata is invalid.")
        reference = saved.get("manifest")
        if not isinstance(reference, dict) or reference.get("digest") != action.get(
            side + "_digest"
        ):
            raise ValueError("The publication snapshot differs from its frozen digest.")
        validate_snapshot_state(operation, side, manifest)
    return prepared, source
