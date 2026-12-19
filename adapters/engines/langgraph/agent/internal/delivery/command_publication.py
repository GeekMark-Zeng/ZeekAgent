"""Apply finite command output through durable, ownership-checked file operations."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.operations import (
    operation_row,
    save_operation,
)
from zeekagent.adapters.filesystem.api.file_writes import change
from zeekagent.adapters.storage.api.operation_tables import retention_pins
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.changes import ChangeFile, FileState
from zeekagent.domain.command_receipts import (
    command_publication_fields,
    command_publication_rejection,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob, SnapshotFile
from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import Operation
from zeekagent.domain.working_copies import WorkingCopy

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def _state(entry: SnapshotFile | None) -> FileState | None:
    return (
        FileState(
            kind="file",
            digest=entry.digest,
            byte_length=entry.byte_length,
            executable=entry.executable,
        )
        if entry is not None
        else None
    )


def _differences(before: FileManifest, after: FileManifest, paths: list[str]) -> list[ChangeFile]:
    source = {entry.path: entry for entry in before.files}
    result = {entry.path: entry for entry in after.files}
    changed = sorted(
        path for path in source.keys() | result.keys() if source.get(path) != result.get(path)
    )
    ancestors = {
        "/".join(parts[:index])
        for path in changed
        for parts in [path.split("/")]
        for index in range(1, len(parts))
    }
    if (
        any(path not in paths for path in changed)
        or set(before.directories) - set(after.directories)
        or (set(after.directories) - set(before.directories)) - ancestors
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "The command changed files or directories outside its declared write paths.",
            403,
        )
    return [change(path, _state(source.get(path)), _state(result.get(path))) for path in changed]


async def _manifests(
    tools: "FileToolMiddleware",
    copy: WorkingCopy,
    command: Operation,
    before: dict[str, Any],
    after: dict[str, Any],
) -> tuple[FileManifest, FileManifest]:
    assert tools.mutations is not None
    manifests = []
    async with tools.journal.database.engine.connect() as connection:
        for side, snapshot in (("before", before), ("after", after)):
            identifier = command.normalized_action.get(side + "_snapshot_id")
            if identifier != snapshot.get("snapshot_id"):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The command snapshot identity changed.", 409
                )
            saved = await connection.scalar(
                select(file_snapshots.c.snapshot_json).where(
                    file_snapshots.c.id == identifier,
                    file_snapshots.c.workspace_id == copy.workspace_id,
                )
            )
            if saved is None or saved["manifest"]["digest"] != snapshot.get("digest"):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The command snapshot is unavailable.", 409
                )
            manifests.append(
                await asyncio.to_thread(
                    tools.mutations.writes.store.verify,
                    SnapshotBlob.model_validate(saved["manifest"]),
                )
            )
    return manifests[0], manifests[1]


def _request_digest(
    command: Operation, before: dict[str, Any], after: dict[str, Any], write_paths: list[str]
) -> str:
    from zeekagent.domain.publication_receipts import publication_request_digest

    return publication_request_digest(
        {"source_operation_id": command.id}, before, after, write_paths
    )


async def _require_module_inputs(
    tools: "FileToolMiddleware", before: FileManifest, paths: list[str]
) -> None:
    """Reject saved outputs computed from superseded accepted prerequisite contents."""
    if not paths or tools.configuration.development_id is None:
        return
    from zeekagent.adapters.storage.api.module_pipeline import load_pipeline
    from zeekagent.security.module_scope_inputs import prerequisite_ids

    async with tools.journal.database.engine.connect() as connection:
        state = await load_pipeline(connection, tools.configuration.development_id)
    if state is None:
        return
    modules = {module.id: module for module in state.plan.modules}
    changed = {path.casefold() for path in paths}
    dependencies = {
        prerequisite
        for module in state.plan.modules
        if changed.intersection(path.casefold() for path in module.files)
        for prerequisite in prerequisite_ids(state, [module.id])
    }
    captured = {entry.path: entry.digest for entry in before.files}
    for identifier in dependencies:
        delivery = state.deliveries.get(identifier)
        digests = delivery.snapshot.get("file_digests") if delivery is not None else None
        if (
            delivery is None
            or delivery.status != "accepted"
            or not isinstance(digests, dict)
            or any(
                path not in digests or captured.get(path) != digests[path]
                for path in modules[identifier].files
            )
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The command's module dependencies or accepted module input changed "
                "before publication.",
                403,
            )


async def publish_command_changes(
    tools: "FileToolMiddleware",
    call: FileMutationCall,
    copy: WorkingCopy,
    command: Operation,
    before: dict[str, Any],
    after: dict[str, Any],
    write_paths: list[str],
    authorize: Callable[[], Awaitable[None]],
) -> dict[str, JsonValue]:
    """Preserve both accepted outputs and definite pre-effect rejections durably."""
    try:
        return await _apply_command_output(
            tools, call, copy, command, before, after, write_paths, authorize
        )
    except ServiceError as error:
        from zeekagent.adapters.storage.api.task_scope_admission import TaskScopeDenied

        if isinstance(error, TaskScopeDenied):
            # A temporary scope barrier is not a permanent rejection of saved command output.
            raise
        if error.code in {ErrorCode.MERGE_CONFLICT, ErrorCode.PERMISSION_DENIED}:
            await _record_rejection(tools, call, copy, command, before, after, write_paths, error)
        raise


async def _record_rejection(
    tools: "FileToolMiddleware",
    call: FileMutationCall,
    copy: WorkingCopy,
    command: Operation,
    before: dict[str, Any],
    after: dict[str, Any],
    write_paths: list[str],
    error: ServiceError,
) -> None:
    service = tools.processes.operations
    logical_key = call.logical_key + ":publish"
    async with tools.file_lock:
        from zeekagent.adapters.storage.api.operation_tables import operations

        async with service.database.engine.connect() as connection:
            completed = await connection.scalar(
                select(operations.c.id)
                .where(
                    operations.c.snapshot_json["normalized_action"]["publication_key"].as_string()
                    == logical_key,
                    operations.c.snapshot_json["normalized_action"]["tool"].as_string()
                    == "apply_publication_file",
                    operations.c.status == "succeeded",
                    operations.c.run_id == tools.run.id,
                    operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                    == copy.id,
                )
                .limit(1)
            )
        if completed is not None:
            return
        previous = await service.find_run_operation(tools.run.id, logical_key)
        if previous is None:
            previous = await service.register(
                logical_key,
                {
                    "tool": "apply_command_changes",
                    "request_digest": _request_digest(command, before, after, write_paths),
                    "source_operation_id": command.id,
                    "write_paths": [path for path in write_paths],
                    "before_snapshot_id": before["snapshot_id"],
                    "after_snapshot_id": after["snapshot_id"],
                    "before_digest": before["digest"],
                    "after_digest": after["digest"],
                    "changes": [],
                },
                {"root_path": copy.root_path, "workspace_id": copy.workspace_id},
                command.execution_context,
                run_id=tools.run.id,
                generation=tools.run.generation,
                invocation_id=tools.observer.invocation_id,
            )
        if previous.status != "not_started":
            return
        result: dict[str, JsonValue] = {
            **command_publication_fields(previous),
            "status": "rejected",
            "published_paths": [],
            "error": {
                "code": str(error.code),
                "message": error.message,
                "status_code": error.status_code,
            },
        }
        command_publication_rejection(result, previous)
        async with tools.journal.database.transaction() as transaction:
            current = Operation.model_validate(
                (await operation_row(transaction, previous.id))["snapshot_json"]
            )
            if current.status != "not_started":
                return
            # No live effect started: record rejection without advancing the live file epoch.
            await save_operation(transaction, current, status="failed", result=result)
            for snapshot in (before, after):
                await transaction.connection.execute(
                    insert(retention_pins)
                    .values(
                        target_kind="snapshot",
                        target_id=snapshot["snapshot_id"],
                        owner_kind="operation",
                        owner_id=current.id,
                        reason="Rejected command publication evidence",
                    )
                    .on_conflict_do_nothing()
                )


async def _apply_command_output(
    tools: "FileToolMiddleware",
    call: FileMutationCall,
    copy: WorkingCopy,
    command: Operation,
    before: dict[str, Any],
    after: dict[str, Any],
    write_paths: list[str],
    authorize: Callable[[], Awaitable[None]],
) -> dict[str, JsonValue]:
    """Publish once after all targets pass CAS; uncertain partial writes require recovery.

    The source process receipt remains attached to the shell call. Publication is
    a distinct operation so replay never reruns the command, and an unknown batch
    can be reconciled independently. The caller must not hold tools.file_lock.
    """
    if tools.files is None or tools.mutations is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The command copy is not prepared.", 409)
    service = tools.processes.operations
    current = await service.get(command.id)
    if (
        current.action_digest != command.action_digest
        or (current.run_id, current.generation, current.invocation_id)
        != (tools.run.id, tools.run.generation, tools.observer.invocation_id)
        or current.execution_context.working_copy_id != copy.id
        or current.normalized_action.get("tool") != "run_shell"
        or current.normalized_action.get("execution_scope") != "command_snapshot"
        or current.normalized_action.get("write_paths") != write_paths
        or current.target.get("root_path") != copy.root_path
        or Path(copy.root_path) != tools.files.root
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The command publication identity changed.", 409
        )
    process = await tools.processes.for_operation(current.id)
    try:
        receipt = process_receipt(current.result, process, current)
    except ValueError as error:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The command receipt is invalid.", 409
        ) from error
    if (
        current.status != "succeeded"
        or process.status != "exited"
        or receipt.get("exit_code") != 0
        or receipt.get("termination_reason") != "completed"
        or process.exit_code != 0
        or process.termination_reason != "completed"
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Only a confirmed successful command can publish files.",
            409,
        )
    from zeekagent.adapters.engines.langgraph.agent.internal.delivery.change_publication import (
        publish_frozen_changes,
    )

    return await publish_frozen_changes(
        tools,
        copy,
        before,
        after,
        write_paths,
        {"source_operation_id": current.id},
        call.logical_key + ":publish",
        authorize,
        publication_tool="apply_command_changes",
        execution_context=current.execution_context,
    )
