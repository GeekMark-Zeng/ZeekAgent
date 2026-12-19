"""Journal file-tool effects with durable before/after controlled snapshots."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    OperationLease,
    OperationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.working_copies import (
    owned_thread,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.model_selection import (
    ModelResolver,
)
from zeekagent.adapters.filesystem.api.file_writes import FileWrites, PreparedFileWrite
from zeekagent.adapters.filesystem.api.workspace_capture import CapturedTree, StableCapture
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl, Repository
from zeekagent.adapters.storage.api.artifact_tables import artifacts
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_records import require_idle_processes
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.adapters.storage.api.validation_boundaries import isolated_workspace_operations
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.config import AppSettings
from zeekagent.domain.changes import ChangeFile, FileState
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_receipts import file_receipt, file_result_fields
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.domain.file_tools import WRITE_TOOLS
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.resources import ExecutionMode
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest, new_id
from zeekagent.domain.working_copies import WorkingCopy, WorkingCopySettings


async def mutated_paths(
    database: Database,
    copy_id: str,
    *,
    invocation_id: str | None = None,
    run_id: str | None = None,
) -> tuple[str, ...]:
    async with database.engine.connect() as connection:
        values = (
            (
                await connection.execute(
                    select(operations.c.snapshot_json).where(
                        operations.c.snapshot_json["execution_context"][
                            "working_copy_id"
                        ].as_string()
                        == copy_id,
                        operations.c.status.in_(["running", "unknown", "succeeded"]),
                        *([operations.c.run_id == run_id] if run_id is not None else []),
                        *(
                            [
                                operations.c.snapshot_json["invocation_id"].as_string()
                                == invocation_id
                            ]
                            if invocation_id is not None
                            else []
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
    paths = set()
    for value in values:
        action = value["normalized_action"]
        if action.get("tool") in WRITE_TOOLS:
            paths.add(str(value["target"]["path"]))
        if action.get("tool") in {
            *WRITE_TOOLS,
            "apply_command_changes",
            "apply_task_changes",
            "apply_publication_file",
        }:
            changes = action.get("changes", [])
            for item in changes:
                before, after = item.get("before_state"), item.get("after_state")
                if (before and before.get("kind") == "file") or (
                    after and after.get("kind") == "file"
                ):
                    paths.add(str(item["path"]))
    return tuple(sorted(paths))


@dataclass
class FileMutationCall:
    logical_key: str
    operation: Operation | None = None
    tool_call_id: str = ""
    attempt_id: str = ""
    source_message_id: str | None = None


class FileMutationService:
    def __init__(
        self,
        operations: OperationService,
        settings: AppSettings,
        writes: FileWrites,
        run: Run,
        invocation_id: str,
        execution_mode: ExecutionMode = "trusted_local",
        task_context: dict[str, JsonValue] | None = None,
    ) -> None:
        self.operations, self.settings, self.writes = operations, settings, writes
        self.run, self.invocation_id = run, invocation_id
        self.database = operations.database
        self.execution_mode = execution_mode
        self.task_context = task_context or {}

    async def execute(
        self,
        name: str,
        args: dict[str, Any],
        copy: WorkingCopy,
        call: FileMutationCall,
        control: CaptureControl,
        authorize: Callable[[], Awaitable[None]],
        started: Callable[[], Awaitable[None]],
    ) -> dict[str, JsonValue]:
        request_digest = content_digest({"tool": name, "arguments": args})
        target: dict[str, JsonValue] = {
            "path": args["path"],
            "root_path": copy.root_path,
            "workspace_id": copy.workspace_id,
        }
        previous = await self.operations.find_run_operation(self.run.id, call.logical_key)
        if previous is not None:
            call.operation = previous
            if (
                previous.normalized_action.get("request_digest") != request_digest
                or previous.target != target
                or previous.generation != self.run.generation
                or previous.invocation_id != self.invocation_id
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The tool call identity changed.", 409
                )
            if previous.status == "succeeded":
                try:
                    return file_receipt(previous.result, previous)
                except ValueError:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The saved file receipt is invalid.",
                        409,
                        details={"recovery_required": True},
                    ) from None
            if previous.status != "not_started":
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "This tool call requires explicit reconciliation.",
                    409,
                    details={"recovery_required": True},
                )
        async with self.database.engine.connect() as connection:
            await require_idle_processes(connection, copy.id)
            private_operations = await isolated_workspace_operations(connection, copy.id)
            unknown = await connection.scalar(
                select(operations.c.id)
                .where(
                    operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                    == copy.id,
                    operations.c.status.in_(["running", "unknown"]),
                    operations.c.snapshot_json["normalized_action"]["tool"]
                    .as_string()
                    .in_(
                        (
                            *WRITE_TOOLS,
                            "run_shell",
                            "apply_command_changes",
                            "apply_task_changes",
                            "apply_publication_file",
                        )
                    ),
                    operations.c.id.not_in(private_operations),
                )
                .limit(1)
            )
        if unknown is not None:
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the copy's pending effect before writing.",
                409,
                details={"recovery_required": True, "operation_id": unknown},
            )

        if previous is None:
            prepared = await owned_thread(lambda: self.writes.prepare(name, args, control), control)
        else:
            saved_changes = previous.normalized_action.get("changes")
            if not isinstance(saved_changes, list):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The prepared changes are unavailable; reconcile this operation.",
                    409,
                    details={"recovery_required": True},
                )
            changes = [ChangeFile.model_validate(item) for item in saved_changes]
            selected = next(item for item in changes if item.path == args["path"])
            prepared = PreparedFileWrite(
                selected.path,
                changes,
                selected.before_state,
                selected.after_state,
                str(previous.normalized_action["tree_digest"])
                if "tree_digest" in previous.normalized_action
                else None,
            )
        user, project = await ModelResolver(self.database, self.settings).documents(
            copy.workspace_id
        )
        patch = project.settings.get("working_copies", {})
        if not isinstance(patch, dict) or set(patch) - {"exclude"}:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Projects may only add capture exclusions.", 422
            )
        project_settings = WorkingCopySettings.model_validate(patch)
        paths = tuple(
            sorted(
                {
                    *await mutated_paths(self.database, copy.id),
                    *(item.path for item in prepared.changes),
                }
            )
        )
        capture = StableCapture(
            self.writes.store,
            self.settings.working_copies,
            control,
            project_settings.exclude,
            include_empty_directories=True,
            force_include=paths,
        )
        root = self.writes.files.root
        identity = {
            "device": self.writes.files.root_identity[0],
            "inode": self.writes.files.root_identity[1],
        }

        def snapshot() -> tuple[CapturedTree, FileManifest]:
            tree = capture.capture(root, identity, expected_git=copy.kind == "worktree")
            manifest = self.writes.store.verify(tree.manifest)
            self.writes.check(prepared, control)
            self.check_state(prepared.path, prepared.before, manifest)
            return tree, manifest

        if previous is None:
            before_tree, before_manifest = await owned_thread(snapshot, control)
            before_id, after_id = new_id("snapshot"), new_id("snapshot")
            call.operation = await self.operations.register(
                call.logical_key,
                {
                    **self.task_context,
                    "tool": name,
                    "request_digest": request_digest,
                    "arguments": args,
                    "changes": [item.model_dump(mode="json") for item in prepared.changes],
                    "before_snapshot_id": before_id,
                    "after_snapshot_id": after_id,
                    **(
                        {"tree_digest": prepared.tree_digest}
                        if prepared.tree_digest is not None
                        else {}
                    ),
                },
                target,
                ExecutionContext(mode=self.execution_mode, working_copy_id=copy.id),
                run_id=self.run.id,
                generation=self.run.generation,
                invocation_id=self.invocation_id,
            )
        else:
            before_id = str(previous.normalized_action["before_snapshot_id"])
            after_id = str(previous.normalized_action["after_snapshot_id"])
            async with self.database.engine.connect() as connection:
                saved = await connection.scalar(
                    select(file_snapshots.c.snapshot_json).where(file_snapshots.c.id == before_id)
                )
            if saved is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The prepared snapshot is unavailable; reconcile this operation.",
                    409,
                    details={"recovery_required": True},
                )
            before_tree = CapturedTree(
                SnapshotBlob.model_validate(saved["manifest"]),
                Repository("snapshot"),
                datetime.fromisoformat(saved["captured_at"]),
            )
            before_manifest = self.writes.store.verify(before_tree.manifest)
            await owned_thread(lambda: self.writes.check(prepared, control), control)
        assert call.operation is not None
        before_artifacts = await self.publish(
            copy, call.operation, before_id, before_tree, before_manifest
        )
        await authorize()
        await owned_thread(lambda: self.writes.check(prepared, control), control)
        effect: OperationLease | None = None
        try:
            from zeekagent.adapters.storage.api.task_scope_admission import file_admission

            async with file_admission(
                self.database,
                self.run,
                root,
                [
                    (
                        prepared.path,
                        "delete"
                        if prepared.after is None
                        else "create"
                        if prepared.before is None
                        else "write",
                        name == "delete_directory",
                    )
                ],
            ):
                await authorize()
                effect = await self.operations.record_start(
                    call.operation.id, call.operation.version
                )
                call.operation = effect.operation
                await started()
                await owned_thread(lambda: self.writes.apply(prepared, control), control)

            def capture_after() -> tuple[CapturedTree, FileManifest]:
                tree = capture.capture(root, identity, expected_git=copy.kind == "worktree")
                manifest = self.writes.store.verify(tree.manifest)
                return tree, manifest

            after_tree, after_manifest = await owned_thread(capture_after, control)
            self.check_state(prepared.path, prepared.after, after_manifest)
            after_artifacts = await self.publish(
                copy, call.operation, after_id, after_tree, after_manifest
            )
            result: dict[str, JsonValue] = {
                **file_result_fields(call.operation),
                "before_snapshot_id": before_id,
                "after_snapshot_id": after_id,
                "before_manifest_artifact_id": before_artifacts[0],
                "after_manifest_artifact_id": after_artifacts[0],
                "before_file_artifact_id": before_artifacts[1],
                "after_file_artifact_id": after_artifacts[1],
            }
            call.operation = await self.operations.record_result(effect, "succeeded", result)
            return result
        except BaseException as error:
            from zeekagent.adapters.storage.api.task_scope_admission import TaskScopeDenied

            if isinstance(error, TaskScopeDenied) and effect is None:
                raise
            current = await self.operations.get(call.operation.id)
            if current.status == "running":
                if effect is not None:
                    current = await self.operations.record_result(effect, "unknown", None)
                else:
                    await self.operations.quarantine(current.id)
                    current = await self.operations.get(current.id)
            call.operation = current
            if current.status == "unknown":
                await self.operations.quarantine(current.id)
            if isinstance(error, asyncio.CancelledError) or not isinstance(error, Exception):
                raise
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "The file effect or its snapshot is uncertain; reconcile before continuing.",
                409,
                details={"operation_id": current.id, "recovery_required": True},
            ) from None

    @staticmethod
    def check_state(path: str, expected: FileState | None, manifest: FileManifest) -> None:
        entry = next((entry for entry in manifest.files if entry.path == path), None)
        actual = (
            FileState(
                kind="file",
                digest=entry.digest,
                byte_length=entry.byte_length,
                executable=entry.executable,
            )
            if entry
            else None
        )
        if entry is None and (
            path in manifest.directories
            or any(item.path.startswith(path + "/") for item in manifest.files)
        ):
            actual = FileState(kind="directory")
        if actual != expected or (expected is None and path in manifest.directories):
            raise ServiceError(
                ErrorCode.MERGE_CONFLICT, "The file changed before its snapshot was captured.", 409
            )

    async def publish(
        self,
        copy: WorkingCopy,
        operation: Operation,
        identifier: str,
        tree: CapturedTree,
        manifest: FileManifest,
    ) -> tuple[str, str | None]:
        async with self.database.transaction() as transaction:
            handles = await publish_snapshot(
                transaction,
                identifier=identifier,
                workspace_id=copy.workspace_id,
                session_id=copy.session_id,
                job_id=None,
                run_id=self.run.id,
                reference=tree.manifest,
                manifest=manifest,
                captured_at=tree.captured_at,
                owner_kind="operation",
                owner_id=operation.id,
                preferred_path=str(operation.target["path"]),
                repository=tree.repository,
            )
            entry = next(
                (entry for entry in manifest.files if entry.path == operation.target["path"]), None
            )
            if handles is not None:
                return handles[tree.manifest.digest], handles[entry.digest] if entry else None
            artifact_id = await transaction.connection.scalar(
                select(artifacts.c.id).where(
                    artifacts.c.snapshot_json["origin"]["snapshot_id"].as_string() == identifier,
                    artifacts.c.snapshot_json["digest"].as_string() == tree.manifest.digest,
                )
            )
            file_id = (
                await transaction.connection.scalar(
                    select(artifacts.c.id).where(
                        artifacts.c.snapshot_json["origin"]["snapshot_id"].as_string()
                        == identifier,
                        artifacts.c.snapshot_json["digest"].as_string() == entry.digest,
                    )
                )
                if entry
                else None
            )
        assert isinstance(artifact_id, str)
        return artifact_id, file_id
