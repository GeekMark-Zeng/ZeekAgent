"""One durable CAS engine for publishing command outputs and frozen task changes."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.engines.langgraph.execution.api.operations import OperationLease
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.change_apply_files import check_root, observe
from zeekagent.adapters.filesystem.api.file_writes import change
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.file_ownership import exact_path, require_write
from zeekagent.adapters.storage.api.operation_tables import operations, retention_pins
from zeekagent.adapters.storage.api.process_records import require_idle_processes
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.changes import ChangeFile, FileState
from zeekagent.domain.command_receipts import command_publication_rejection
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.publication_receipts import (
    publication_fields,
    publication_receipt,
    publication_request_digest,
)
from zeekagent.domain.working_copies import WorkingCopy

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def load_manifests(
    tools: "FileToolMiddleware", copy: WorkingCopy, *snapshots: dict[str, Any]
) -> tuple[FileManifest, ...]:
    assert tools.mutations is not None
    result = []
    async with tools.journal.database.engine.connect() as connection:
        for snapshot in snapshots:
            saved = await connection.scalar(
                select(file_snapshots.c.snapshot_json).where(
                    file_snapshots.c.id == snapshot.get("snapshot_id"),
                    file_snapshots.c.workspace_id == copy.workspace_id,
                )
            )
            if saved is None or saved["manifest"]["digest"] != snapshot.get("digest"):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The publication snapshot is unavailable or changed.",
                    409,
                )
            result.append(
                await asyncio.to_thread(
                    tools.mutations.writes.store.verify,
                    SnapshotBlob.model_validate(saved["manifest"]),
                )
            )
    return tuple(result)


async def publish_frozen_changes(
    tools: "FileToolMiddleware",
    copy: WorkingCopy,
    before: dict[str, Any],
    after: dict[str, Any],
    write_paths: list[str],
    source: dict[str, Any],
    publication_key: str,
    authorize: Callable[[], Awaitable[None]],
    *,
    publication_tool: str,
    execution_context: ExecutionContext,
    authorize_item: Callable[[str], Awaitable[None]] | None = None,
) -> dict[str, JsonValue]:
    from zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_publication import (
        _differences,
        _require_module_inputs,
    )
    from zeekagent.adapters.engines.langgraph.agent.internal.delivery.publication_files import (
        apply_items,
        remaining_preflight,
        retained_items,
    )

    if tools.files is None or tools.mutations is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The publication workspace is missing.", 409
        )
    service = tools.processes.operations
    request_digest = publication_request_digest(source, before, after, write_paths)
    logical_key = publication_key

    async def authorize_file(path: str) -> None:
        if authorize_item is not None:
            await authorize_item(path)
        else:
            await authorize()

    def reused(previous: Operation | None) -> dict[str, JsonValue] | None:
        if previous is None:
            return None
        if previous.normalized_action.get("request_digest") != request_digest:
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The saved publication changed.", 409)
        if previous.status == "succeeded":
            try:
                return publication_receipt(previous.result, previous)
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
    before_manifest, after_manifest = await load_manifests(tools, copy, before, after)
    changes = _differences(before_manifest, after_manifest, write_paths)
    files = tools.files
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
        from ..tasks.module_pipeline_guard import (
            authorize_module_write,
        )

        # The private process was admitted earlier; its live output is a new write boundary.
        # Completed publication receipts return above, so this never replays settled effects.
        changed_paths = [item.path for item in changes]
        if publication_tool == "apply_command_changes":
            await _require_module_inputs(tools, before_manifest, changed_paths)
        if publication_tool == "apply_command_changes":
            await authorize_module_write(tools, changed_paths)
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
                if publication_tool == "apply_command_changes":
                    await require_write(transaction.connection, development_id, root, path)

        saved_items = await retained_items(tools, logical_key, copy.id, request_digest)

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
            if remaining_preflight(files, planned, saved_items):
                raise ServiceError(
                    ErrorCode.MERGE_CONFLICT, "A command output changed before publication.", 409
                )
            return planned

        planned = await owned_thread(prepare, control)
        if previous is None:
            previous = await service.register(
                logical_key,
                {
                    "tool": publication_tool,
                    "request_digest": request_digest,
                    "publication_key": logical_key,
                    **source,
                    "write_paths": [path for path in write_paths],
                    "before_snapshot_id": before["snapshot_id"],
                    "after_snapshot_id": after["snapshot_id"],
                    "before_digest": before["digest"],
                    "after_digest": after["digest"],
                    "root_identity": {"device": identity["device"], "inode": identity["inode"]},
                    "changes": [item.model_dump(mode="json") for item in planned],
                },
                {"root_path": copy.root_path, "workspace_id": copy.workspace_id},
                execution_context,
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
            if await owned_thread(
                lambda: remaining_preflight(files, planned, saved_items), control
            ):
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
            from zeekagent.adapters.storage.api.task_scope_admission import file_admission

            async with file_admission(
                tools.journal.database,
                tools.run,
                root,
                [
                    (
                        item.path,
                        "delete"
                        if item.after_state is None
                        else "create"
                        if item.before_state is None
                        else "write",
                        item.before_state is not None and item.before_state.kind == "directory",
                    )
                    for item in planned
                    if (item.after_state is None or item.after_state.kind != "directory")
                ],
            ):
                await authorize()
                await apply_items(tools, previous, planned, saved_items, control, authorize_file)
                lease = await service.record_start(previous.id, previous.version)
            result = publication_fields(lease.operation)
            await service.record_result(lease, "succeeded", result)
            return result
        except BaseException as error:
            if lease is None:
                raise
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
