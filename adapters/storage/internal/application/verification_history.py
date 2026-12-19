"""Read immutable review inputs and settled probes without exposing storage tables to agents."""

from collections.abc import Collection
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.operations import Operation
from zeekagent.domain.working_copies import WorkingCopy


async def review_input_history(
    connection: AsyncConnection,
    workspace_id: str | None,
    snapshot_ids: Collection[str | None],
    invocation_ids: Collection[str],
) -> tuple[list[tuple[str, str]], dict[str, str]]:
    rows = (
        await connection.execute(
            select(
                file_snapshots.c.id,
                file_snapshots.c.snapshot_json["manifest"]["digest"].as_string(),
            ).where(
                file_snapshots.c.id.in_(snapshot_ids),
                file_snapshots.c.workspace_id == workspace_id,
            )
        )
    ).all()
    started = (
        await connection.execute(
            select(invocations.c.id, invocations.c.created_at).where(
                invocations.c.id.in_(invocation_ids)
            )
        )
    ).all()
    return [(row[0], row[1]) for row in rows], {str(row[0]): str(row[1]) for row in started}


async def settled_probe_history(
    connection: AsyncConnection, run_id: str, generation: int, invocation_id: str
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    rows = (
        await connection.execute(
            select(processes.c.snapshot_json, operations.c.snapshot_json)
            .join(operations, operations.c.id == processes.c.operation_id)
            .where(
                processes.c.run_id == run_id,
                processes.c.snapshot_json["generation"].as_integer() == generation,
                processes.c.snapshot_json["invocation_id"].as_string() == invocation_id,
                processes.c.status == "exited",
                operations.c.status == "succeeded",
            )
        )
    ).all()
    return [(row[0], row[1]) for row in rows]


def _operation_kind(operation: Operation, roots: set[str]) -> str | None:
    """Count recorded input paths only. Never infer command success from the journal."""

    def inside(value: object) -> bool:
        if not isinstance(value, str):
            return False
        try:
            return validate_snapshot_path(value).partition("/")[0] in roots
        except ValueError:
            return False

    action = operation.normalized_action
    target = operation.target.get("path")
    arguments = action.get("arguments")
    if not isinstance(arguments, dict) or not inside(target):
        return None
    if action.get("tool") in ("write_file", "edit_file") and isinstance(target, str):
        changes = action.get("changes")

        def scoped_change(item: object) -> bool:
            if not isinstance(item, dict):
                return False
            path = item.get("path")
            if path == target:
                return item.get("old_path") in (None, target)
            # A first write can materialize its missing ancestors in the same receipt.
            after = item.get("after_state")
            return (
                action.get("tool") == "write_file"
                and isinstance(path, str)
                and inside(path)
                and target.startswith(path + "/")
                and item.get("kind") == "add"
                and item.get("old_path") is None
                and item.get("before_state") is None
                and item.get("before_hash") is None
                and isinstance(after, dict)
                and after.get("kind") == "directory"
            )

        if (
            arguments.get("path") == target
            and isinstance(changes, list)
            and all(scoped_change(item) for item in changes)
            and any(isinstance(item, dict) and item.get("path") == target for item in changes)
        ):
            return "file_edits"
    if (
        action.get("tool") == "run_validation"
        and action.get("execution_scope") == "readonly_snapshot"
        and arguments.get("cwd") == target
        and all(
            isinstance(paths, list) and paths and all(inside(value) for value in paths)
            for paths in (arguments.get("input_paths"), action.get("closed_input_paths"))
        )
    ):
        return "snapshot_validations"
    return None


async def operation_scope_counts(
    connection: AsyncConnection,
    *,
    run_id: str,
    generation: int,
    copy: WorkingCopy,
    roots: set[str],
) -> dict[str, int] | None:
    """Report counts only for a complete, single-copy journal inside the authorized roots."""
    counts = {"file_edits": 0, "snapshot_validations": 0}
    statement = select(operations.c.status, operations.c.snapshot_json).where(
        operations.c.run_id == run_id
    )
    async with connection.stream(statement) as records:
        async for status, row in records.yield_per(32):
            try:
                op = Operation.model_validate(row)
            except ValueError:
                return None
            context = op.execution_context
            if (
                (op.run_id, op.generation) != (run_id, generation)
                or status != "succeeded"
                or op.status != status
                or context.mode != "trusted_local"
                or context.trusted_host_mcp
                or context.working_copy_id != copy.id
                or context.environment_id is not None
                or op.target.get("root_path") != copy.root_path
                or op.target.get("workspace_id", copy.workspace_id) != copy.workspace_id
            ):
                return None
            kind = _operation_kind(op, roots)
            if not kind:
                return None
            counts[kind] += 1
    return counts if counts["file_edits"] else None
