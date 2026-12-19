"""Recognize private snapshot processes without weakening live source-writer barriers."""

from pathlib import PurePosixPath, PureWindowsPath

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.run_tables import config_snapshots, runs
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import (
    file_snapshots,
    working_copies,
)
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process, ScopedShellInput
from zeekagent.domain.serialization import content_digest


def _isolated_action(operation: Operation) -> bool:
    action = operation.normalized_action
    before, after = action.get("before_snapshot_id"), action.get("after_snapshot_id")
    if not isinstance(before, str) or not before or not isinstance(after, str) or not after:
        return False
    if action.get("tool") == "run_validation":
        return action.get("execution_scope") == "readonly_snapshot" and before == after
    if action.get("tool") != "run_shell" or action.get("execution_scope") != "command_snapshot":
        return False
    request = ScopedShellInput.model_validate(action.get("arguments"))
    return (
        request.write_paths is not None
        and action.get("write_paths") == request.write_paths
        and before != after
        and not request.background
        and request.sandbox_permissions == "use_default"
        and not request.network_targets
        and not PureWindowsPath(request.cwd).drive
        and not PureWindowsPath(request.cwd).root
        and not PurePosixPath(request.cwd).is_absolute()
        and ".." not in PureWindowsPath(request.cwd).parts
        and isinstance(action.get("capture_config_digest"), str)
        and bool(action["capture_config_digest"])
        and operation.target.get("path") == request.cwd
    )


async def isolated_workspace_operations(
    connection: AsyncConnection, copy_id: str
) -> frozenset[str]:
    """Only executor-created snapshot processes in the current live owner are exempt.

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
                config.get("task_scope_required") is not True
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
                or not _isolated_action(operation)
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
    # Read callers use one SQLite view. Check the small active set first so idle
    # workspaces skip the snapshot/owner joins and newly admitted jobs never get
    # compared against an older list of private operations.
    active = (
        await connection.execute(
            select(processes.c.id, processes.c.operation_id, processes.c.status).where(
                processes.c.status.in_(["starting", "running", "stopping", "recovery_required"]),
                processes.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                == copy_id,
            )
        )
    ).all()
    if not active:
        return []
    isolated = await isolated_workspace_operations(connection, copy_id)
    return [
        identifier
        for identifier, operation, status in active
        if status == "recovery_required" or operation not in isolated
    ]
