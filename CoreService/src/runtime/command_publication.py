"""Apply finite command output through durable, ownership-checked file operations."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.application.operations import OperationLease, operation_row, save_operation
from zeekagent.application.process_records import require_idle_processes
from zeekagent.application.working_copies import owned_thread
from zeekagent.domain.changes import ChangeFile, FileState
from zeekagent.domain.command_receipts import (
    command_publication_fields,
    command_publication_receipt,
    command_publication_rejection,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob, SnapshotFile
from zeekagent.domain.operation_receipts import process_receipt
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.integrations.file_writes import change
from zeekagent.persistence.change_apply_files import (
    apply_item,
    check_root,
    observe,
    preflight,
)
from zeekagent.persistence.file_ownership import exact_path, require_write
from zeekagent.persistence.operation_tables import operations, retention_pins
from zeekagent.persistence.working_copy_tables import file_snapshots
from zeekagent.persistence.workspace_git import CaptureControl

if TYPE_CHECKING:
    from zeekagent.runtime.file_tools import FileToolMiddleware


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
    return content_digest(
        {
            "source_operation_id": command.id,
            "source_action_digest": command.action_digest,
            "before_snapshot_id": before.get("snapshot_id"),
            "before_digest": before.get("digest"),
            "after_snapshot_id": after.get("snapshot_id"),
            "after_digest": after.get("digest"),
            "write_paths": [path for path in write_paths],
        }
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
    request_digest = _request_digest(current, before, after, write_paths)
    logical_key = call.logical_key + ":publish"

    def reused(previous: Operation | None) -> dict[str, JsonValue] | None:
        if previous is None:
            return None
        if previous.normalized_action.get("request_digest") != request_digest:
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The saved publication changed.", 409)
        if previous.status == "succeeded":
            try:
                return command_publication_receipt(previous.result, previous)
            except ValueError as error:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The publication receipt is invalid.", 409
                ) from error
        if previous.status == "failed":
            try:
                rejected = command_publication_rejection(previous.result, previous)
            except ValueError as error:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The rejected publication receipt is invalid.",
                    409,
                ) from error
            details = rejected["error"]
            assert isinstance(details, dict) and isinstance(details["status_code"], int)
            raise ServiceError(
                ErrorCode(str(details["code"])), str(details["message"]), details["status_code"]
            )
        if previous.status != "not_started":
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the command publication before continuing; it will not be replayed.",
                409,
                details={"operation_id": previous.id, "recovery_required": True},
            )
        return None

    previous = await service.find_run_operation(tools.run.id, logical_key)
    if existing := reused(previous):
        return existing
    before_manifest, after_manifest = await _manifests(tools, copy, current, before, after)
    changes = _differences(before_manifest, after_manifest, write_paths)
    files, store = tools.files, tools.mutations.writes.store
    root = files.root
    control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)
    identity = {"device": tools.files.root_identity[0], "inode": tools.files.root_identity[1]}
    async with tools.file_lock:
        previous = await service.find_run_operation(tools.run.id, logical_key)
        if existing := reused(previous):
            return existing
        await authorize()
        paths = [exact_path(root, path) for path in write_paths]
        if len(set(paths)) != len(paths):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Command write paths contain aliases.", 403
            )
        for path in paths:
            if any(other != path and path.startswith(other + "/") for other in paths):
                raise ServiceError(ErrorCode.PERMISSION_DENIED, "Command file paths overlap.", 403)
        development_id = tools.configuration.development_id
        if development_id is None or tools.configuration.parent_agent_binding is not None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Only the main development owner can publish command files.",
                403,
            )
        async with tools.journal.database.transaction() as transaction:
            await require_idle_processes(transaction.connection, copy.id)
            unknown = await transaction.connection.scalar(
                select(operations.c.id)
                .where(
                    operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                    == copy.id,
                    operations.c.status == "unknown",
                )
                .limit(1)
            )
            if unknown is not None:
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Reconcile the copy's unknown effect before publication.",
                    409,
                    details={"operation_id": unknown, "recovery_required": True},
                )
            for path in write_paths:
                await require_write(transaction.connection, development_id, root, path)

        def prepare() -> list[ChangeFile]:
            check_root(root, identity)
            parents: dict[str, ChangeFile] = {}
            for item in changes:
                if item.after_state is None:
                    continue
                parts = item.path.split("/")
                for index in range(1, len(parts)):
                    path = "/".join(parts[:index])
                    state = observe(root, path, files.max_file_bytes)
                    if state is None:
                        parents[path] = change(path, None, FileState(kind="directory"))
                    elif state.kind != "directory":
                        raise ServiceError(
                            ErrorCode.MERGE_CONFLICT, "A command output parent changed.", 409
                        )
            planned = [
                *sorted(parents.values(), key=lambda item: (item.path.count("/"), item.path)),
                *changes,
            ]
            if preflight(root, planned, files.max_file_bytes):
                raise ServiceError(
                    ErrorCode.MERGE_CONFLICT, "A command output changed before publication.", 409
                )
            return planned

        planned = await owned_thread(prepare, control)
        if previous is None:
            previous = await service.register(
                logical_key,
                {
                    "tool": "apply_command_changes",
                    "request_digest": request_digest,
                    "source_operation_id": current.id,
                    "write_paths": [path for path in write_paths],
                    "before_snapshot_id": before["snapshot_id"],
                    "after_snapshot_id": after["snapshot_id"],
                    "before_digest": before["digest"],
                    "after_digest": after["digest"],
                    "root_identity": {"device": identity["device"], "inode": identity["inode"]},
                    "changes": [item.model_dump(mode="json") for item in planned],
                },
                {"root_path": copy.root_path, "workspace_id": copy.workspace_id},
                current.execution_context,
                run_id=tools.run.id,
                generation=tools.run.generation,
                invocation_id=tools.observer.invocation_id,
            )
        else:
            frozen = previous.normalized_action.get("changes")
            if not isinstance(frozen, list):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The prepared command changes are missing.", 409
                )
            planned = [ChangeFile.model_validate(item) for item in frozen]
            if previous.normalized_action.get("root_identity") != identity:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The publication root identity changed.", 409
                )
            if await owned_thread(lambda: preflight(root, planned, files.max_file_bytes), control):
                raise ServiceError(
                    ErrorCode.MERGE_CONFLICT, "The prepared command output changed.", 409
                )
        async with tools.journal.database.transaction() as transaction:
            for snapshot in (before, after):
                await transaction.connection.execute(
                    insert(retention_pins)
                    .values(
                        target_kind="snapshot",
                        target_id=snapshot["snapshot_id"],
                        owner_kind="operation",
                        owner_id=previous.id,
                        reason="Scoped command publication evidence",
                    )
                    .on_conflict_do_nothing()
                )
        await authorize()
        lease: OperationLease | None = None
        try:
            lease = await service.record_start(previous.id, previous.version)

            def apply() -> None:
                check_root(root, identity)
                if preflight(root, planned, files.max_file_bytes):
                    raise ServiceError(
                        ErrorCode.MERGE_CONFLICT, "A command output changed before apply.", 409
                    )
                for item in planned:
                    apply_item(root, identity, item, store.blobs, control)

            await owned_thread(apply, control)
            result = command_publication_fields(lease.operation)
            await service.record_result(lease, "succeeded", result)
            return result
        except BaseException as error:
            recorded = await service.get(previous.id)
            if recorded.status == "running":
                if lease is not None:
                    recorded = await service.record_result(lease, "unknown", None)
                else:
                    await service.quarantine(recorded.id)
                    recorded = await service.get(recorded.id)
            if recorded.status == "unknown":
                await service.quarantine(recorded.id)
            if isinstance(error, asyncio.CancelledError) or not isinstance(error, Exception):
                raise
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "The command publication is uncertain; reconcile it without rerunning the command.",
                409,
                details={"operation_id": recorded.id, "recovery_required": True},
            ) from error
