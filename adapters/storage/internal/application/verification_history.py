"""Read immutable review inputs and settled probes without exposing storage tables to agents."""

from collections.abc import Collection
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.execution_tables import attempts, invocations
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.tables import events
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


_READ_TOOLS = {
    "read_file": "file_reads",
    "list_directory": "directory_listings",
    "search_content": "content_searches",
}
_OTHER_TOOLS = {
    "read_artifact",
    "search_tools",
    "report_to_coordinator",
    "write_file",
    "edit_file",
    "run_validation",
}


async def _read_counts(
    connection: AsyncConnection, run_id: str, generation: int, session_id: str, roots: set[str]
) -> dict[str, int]:
    """Only attribute paired, successful workspace reads. Never export paths or result bodies."""
    a, e, i = attempts.c, events.c, invocations.c
    expected = await connection.scalar(
        select(func.count()).select_from(attempts).where(a.run_id == run_id, a.kind == "tool")
    )
    if not expected:
        return {}
    payload = e.payload_json
    statement = (
        select(
            e.attempt_id,
            e.invocation_id,
            e.session_id,
            e.generation,
            a.run_id,
            a.invocation_id,
            a.kind,
            a.status,
            i.run_id,
            i.generation,
            payload["tool_name"].as_string(),
            payload["tool_call_id"].as_string(),
            payload["status"].as_string(),
            payload["input"]["path"].as_string(),
        )
        .select_from(
            events.outerjoin(attempts, e.attempt_id == a.id).outerjoin(
                invocations, e.invocation_id == i.id
            )
        )
        .where(e.run_id == run_id, e.type == "tool.execution")
        .order_by(e.sequence)
    )
    counts = dict.fromkeys(_READ_TOOLS.values(), 0)
    pending: dict[str, tuple[str, str, str | None]] = {}
    settled: set[str] = set()
    async with connection.stream(statement) as records:
        async for row in records.yield_per(128):
            attempt, invocation, session, revision = row[:4]
            if (session, revision) != (session_id, generation) or row[4:10] != (
                run_id,
                invocation,
                "tool",
                "succeeded",
                run_id,
                generation,
            ):
                return {}
            tool, call, status, path = row[10:]
            if (
                not call
                or attempt in settled
                or tool not in _READ_TOOLS
                and tool not in _OTHER_TOOLS
            ):
                return {}
            identity = (tool, call, path)
            if status == "running" and attempt not in pending:
                pending[attempt] = identity
                continue
            if status != "succeeded" or pending.pop(attempt, None) != identity:
                return {}
            settled.add(attempt)
            if tool in _READ_TOOLS:
                try:
                    if (
                        not isinstance(path, str)
                        or validate_snapshot_path(path).split("/")[0] not in roots
                    ):
                        return {}
                except ValueError:
                    return {}
                counts[_READ_TOOLS[tool]] += 1
    if pending or len(settled) != expected or not any(counts.values()):
        return {}
    return counts


async def operation_scope_counts(
    connection: AsyncConnection,
    *,
    run_id: str,
    generation: int,
    session_id: str,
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
    if not counts["file_edits"]:
        return None
    counts.update(await _read_counts(connection, run_id, generation, session_id, roots))
    return counts
