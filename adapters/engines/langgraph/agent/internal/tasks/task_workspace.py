"""Rebuild private task candidates from existing confirmed file-operation snapshots."""

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from filelock import FileLock
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.engines.runtime.execution.api.task_read_view import TaskReadView
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.task_cache_locks import acquire_candidate
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.security.task_read_scope import scoped_manifest

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


class TaskWorkspace(TaskReadView):
    """A task-owned cache; successful snapshot receipts are the recovery authority."""

    cache_lease: FileLock | None = None

    def close(self) -> None:
        super().close()
        lease, self.cache_lease = self.cache_lease, None
        if lease is not None:
            lease.release()

    def refresh(self, control: CaptureControl) -> None:
        control.check()
        # Native edits already target this tree. Never overlay mutable host contents.
        self.files.target(".")


async def candidate_operations(tools: "FileToolMiddleware", task_id: str) -> list[dict[str, Any]]:
    async with tools.journal.database.engine.connect() as connection:
        rows = list(
            await connection.scalars(
                select(operations.c.snapshot_json)
                .where(
                    operations.c.snapshot_json["normalized_action"]["task_candidate"]
                    .as_boolean()
                    .is_(True),
                    operations.c.snapshot_json["normalized_action"][
                        "delegation_task_id"
                    ].as_string()
                    == task_id,
                )
                .order_by(operations.c.snapshot_json["created_at"].as_string().desc())
            )
        )
    if any(row["status"] in {"running", "unknown"} for row in rows):
        raise ServiceError(
            ErrorCode.OPERATION_RESULT_UNKNOWN,
            "Reconcile the private task effect before rebuilding or resuming its candidate.",
            409,
            details={"task_id": task_id, "recovery_required": True},
        )
    return [row for row in rows if row["status"] == "succeeded"]


async def candidate_manifest(
    tools: "FileToolMiddleware", task: AgentTask, baseline: FileManifest
) -> FileManifest:
    assert tools.mutations is not None
    edits = await candidate_operations(tools, task.id)
    head = edits[0]["normalized_action"]["after_snapshot_id"] if edits else None
    control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)
    store = tools.mutations.writes.store
    if head is not None:
        async with tools.journal.database.engine.connect() as connection:
            saved = await connection.scalar(
                select(file_snapshots.c.snapshot_json).where(
                    file_snapshots.c.id == head,
                    file_snapshots.c.workspace_id == tools.configuration.workspace_id,
                )
            )
        if saved is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The retained candidate is missing.", 409
            )
        latest = await owned_thread(
            lambda: store.verify(SnapshotBlob.model_validate(saved["manifest"])), control
        )
        # Preserve edited owned files and use only the newly admitted fixed dependency inputs.
        owned = set(task.contract.writable_paths) & {
            row["normalized_action"]["arguments"]["path"] for row in edits
        }
        files = {entry.path: entry for entry in baseline.files if entry.path not in owned}
        files.update({entry.path: entry for entry in latest.files if entry.path in owned})
        return FileManifest(
            files=tuple(sorted(files.values(), key=lambda entry: entry.path)),
            directories=tuple(sorted(set(baseline.directories) | set(latest.directories))),
        )
    return baseline


async def prepare_task_workspace(
    tools: "FileToolMiddleware", baseline: FileManifest
) -> TaskWorkspace:
    configuration = tools.configuration
    assert configuration.development_id and configuration.delegation_task_id
    assert tools.files is not None and tools.mutations is not None
    control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)
    lease = await acquire_candidate(
        tools.settings.data_dir,
        configuration.delegation_task_id,
        f"{tools.observer.invocation_id}:{configuration.delegation_epoch}",
        control,
    )
    try:
        task = await AgentTaskRepository(tools.journal.database, configuration.development_id).get(
            configuration.delegation_task_id
        )
        return await _materialize(tools, task, baseline, control, lease)
    except BaseException:
        lease.release()
        raise


async def _materialize(
    tools: "FileToolMiddleware",
    task: AgentTask,
    baseline: FileManifest,
    control: CaptureControl,
    lease: FileLock,
) -> TaskWorkspace:
    assert tools.files is not None and tools.mutations is not None
    workspace = tools.files
    baseline = scoped_manifest(baseline, task.contract.read_paths)
    candidate = scoped_manifest(
        await candidate_manifest(tools, task, baseline), task.contract.read_paths
    )
    store = tools.mutations.writes.store
    parent = tools.settings.data_dir.resolve() / "task-workspaces"
    root = parent / task.id

    def materialize() -> TaskWorkspace:
        if parent.is_symlink() or parent.is_junction():
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The task cache container is unsafe.", 403
            )
        parent.mkdir(parents=True, exist_ok=True)
        if (
            root.is_symlink()
            or root.is_junction()
            or not root.resolve().is_relative_to(parent.resolve())
        ):
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The task cache path is unsafe.", 403)
        expected = {entry.path for entry in candidate.files}
        if root.exists():
            # The cache contains no authority. Remove only stale regular cache files after
            # the journal above establishes that no uncertain effect is being discarded.
            for directory, children, names in os.walk(root, followlinks=False):
                for name in [*children, *names]:
                    path = Path(directory) / name
                    if path.is_symlink() or path.is_junction():
                        raise ServiceError(
                            ErrorCode.PERMISSION_DENIED, "The task cache contains a link.", 403
                        )
                    if path.is_file() and path.relative_to(root).as_posix() not in expected:
                        path.unlink()
            allowed_directories = set(candidate.directories)
            for entry in candidate.files:
                allowed_directories.update(
                    parent.as_posix()
                    for parent in Path(entry.path).parents
                    if parent.as_posix() != "."
                )
            for directory, _, _ in os.walk(root, topdown=False, followlinks=False):
                path = Path(directory)
                if path != root and path.relative_to(root).as_posix() not in allowed_directories:
                    path.rmdir()
        return TaskWorkspace(
            workspace,
            store,
            baseline,
            task.contract.writable_paths,
            control,
            private_root=root,
            materialized_manifest=candidate,
            read_paths=task.contract.read_paths,
        )

    view = await owned_thread(materialize, control)
    view.cache_lease = lease
    return view
