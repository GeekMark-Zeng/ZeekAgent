"""Recognize current internal validation processes without weakening source-writer barriers."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import content_digest
from zeekagent.persistence.execution_tables import invocations
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.process_tables import processes
from zeekagent.persistence.run_tables import config_snapshots, runs
from zeekagent.persistence.working_copy_tables import file_snapshots, working_copies


async def readonly_validation_operations(
    connection: AsyncConnection, copy_id: str
) -> frozenset[str]:
    """Only executor-created immutable validation in the current live owner is exempt.

    Unknown operations, stale generations, missing snapshots and mismatched identities
    remain writers. The working-copy association stays intact for recovery and final joins.
    """
    rows = (
        await connection.execute(
            select(
                processes.c.snapshot_json,
                operations.c.snapshot_json,
                runs.c.id,
                runs.c.generation,
                config_snapshots.c.snapshot_json,
                working_copies.c.snapshot_json,
                file_snapshots.c.snapshot_json,
                file_snapshots.c.workspace_id,
            )
            .select_from(processes)
            .join(operations, operations.c.id == processes.c.operation_id)
            .join(runs, runs.c.id == processes.c.run_id)
            .join(config_snapshots, config_snapshots.c.id == runs.c.config_snapshot_id)
            .join(working_copies, working_copies.c.id == copy_id)
            .join(
                invocations,
                invocations.c.id == processes.c.snapshot_json["invocation_id"].as_string(),
            )
            .join(
                file_snapshots,
                file_snapshots.c.id
                == operations.c.snapshot_json["normalized_action"][
                    "before_snapshot_id"
                ].as_string(),
            )
            .where(
                processes.c.status.in_(["starting", "running", "stopping"]),
                processes.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                == copy_id,
                operations.c.status.in_(["not_started", "running", "succeeded"]),
                runs.c.status == "running",
                invocations.c.status == "running",
                invocations.c.run_id == runs.c.id,
                invocations.c.generation == runs.c.generation,
            )
        )
    ).all()
    result = set()
    for (
        process_value,
        operation_value,
        run_id,
        generation,
        config,
        copy,
        snapshot,
        workspace_id,
    ) in rows:
        try:
            process = Process.model_validate(process_value)
            operation = Operation.model_validate(operation_value)
            action = operation.normalized_action
            expected_digest = content_digest(
                {
                    "action": action,
                    "target": operation.target,
                    "execution_context": operation.execution_context.model_dump(mode="json"),
                }
            )
            if (
                (config.get("collaboration_mode") not in {"ultrabuild", "deepbuild"})
                or operation.status not in {"not_started", "running", "succeeded"}
                or process.status not in {"starting", "running", "stopping"}
                or (process.run_id, process.generation) != (run_id, generation)
                or (operation.run_id, operation.generation) != (run_id, generation)
                or not process.invocation_id
                or process.invocation_id != operation.invocation_id
                or process.operation_id != operation.id
                or process.job_id is not None
                or operation.job_id is not None
                or process.command_digest != operation.action_digest
                or operation.action_digest != expected_digest
                or process.execution_context != operation.execution_context
                or operation.execution_context.working_copy_id != copy_id
                or operation.execution_context.mode != "trusted_local"
                or operation.execution_context.environment_id is not None
                or operation.execution_context.trusted_host_mcp
                or action.get("tool") != "run_validation"
                or action.get("execution_scope") != "readonly_snapshot"
                or not isinstance(action.get("before_snapshot_id"), str)
                or action.get("before_snapshot_id") != action.get("after_snapshot_id")
                or action.get("snapshot_digest") != snapshot["manifest"]["digest"]
                or copy.get("workspace_id") != workspace_id
                or operation.target.get("root_path") != copy.get("root_path")
            ):
                continue
            result.add(operation.id)
        except (ValueError, TypeError, KeyError):
            continue
    return frozenset(result)


async def source_writer_process_ids(connection: AsyncConnection, copy_id: str) -> list[str]:
    readonly = await readonly_validation_operations(connection, copy_id)
    return list(
        (
            await connection.scalars(
                select(processes.c.id).where(
                    processes.c.status.in_(
                        ["starting", "running", "stopping", "recovery_required"]
                    ),
                    processes.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                    == copy_id,
                    processes.c.operation_id.not_in(readonly),
                )
            )
        ).all()
    )
