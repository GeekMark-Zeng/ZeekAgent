"""Capture current managed files for replay impact checks without rolling them back."""

from pathlib import Path
from typing import Any

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import mutated_paths
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import (
    WorkingCopyService,
    owned_thread,
)
from zeekagent.adapters.filesystem.api.files import load_document
from zeekagent.adapters.filesystem.api.workspace_capture import StableCapture
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.change_diffs import describe_changes
from zeekagent.adapters.storage.api.conversation_tables import workspaces
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.working_copies import WorkingCopySettings


async def capture_replay_files(
    copies: WorkingCopyService,
    copy_id: str | None,
    baseline: dict[str, Any] | None,
    owner_id: str,
    *,
    publish: bool = True,
) -> dict[str, Any]:
    if copy_id is None:
        return {
            "working_copy_id": None,
            "digest": None,
            "current_snapshot_id": None,
            "comparison_snapshot_id": None,
            "comparison_kind": "no_workspace",
            "changed_paths": [],
            "file_differences": [],
        }
    copy = await copies.get(copy_id)
    if copy.status != "ready" or copy.capture_job_id is not None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The working copy is not idle and ready.", 409
        )
    async with copies.database.engine.connect() as connection:
        root = await connection.scalar(
            select(workspaces.c.canonical_root).where(workspaces.c.id == copy.workspace_id)
        )
        baseline_id = baseline["snapshot_id"] if baseline else copy.base_snapshot_id
        saved = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id == baseline_id,
                file_snapshots.c.workspace_id == copy.workspace_id,
            )
        )
    if saved is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The comparison snapshot is unavailable.", 409
        )
    assert isinstance(root, str)
    document = await load_document(Path(root), workspace=True)
    patch = document.settings.get("working_copies", {})
    if not isinstance(patch, dict) or set(patch) - {"exclude"}:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Projects may only add capture exclusions.", 422
        )
    exclusions = WorkingCopySettings.model_validate(patch).exclude
    paths = await mutated_paths(copies.database, copy.id)
    settings = copies.settings.working_copies
    control = CaptureControl(settings.prepare_timeout_seconds)
    store = copies.store

    def capture():  # type: ignore[no-untyped-def]
        directory = Path(copy.root_path)
        info = directory.lstat()
        tree = StableCapture(
            store,
            settings,
            control,
            exclusions,
            include_empty_directories=True,
            force_include=paths,
        ).capture(
            directory,
            {"device": info.st_dev, "inode": info.st_ino},
            expected_git=copy.kind == "worktree",
        )
        before = store.verify(SnapshotBlob.model_validate(saved["manifest"]))
        after = store.verify(tree.manifest)
        differences = describe_changes(before, after, store.blobs.read)
        return tree, after, differences

    tree, manifest, differences = await owned_thread(capture, control)
    digest = content_digest(
        {
            "manifest": tree.manifest.digest,
            "head": tree.repository.snapshot_head(copy.base_head),
            "settings": settings.model_dump(),
            "exclude": list(exclusions),
        }
    )
    identifier = "snapshot_" + content_digest({"replay": owner_id, "files": digest}).removeprefix(
        "sha256:"
    )
    if publish:
        async with copies.database.transaction() as transaction:
            await publish_snapshot(
                transaction,
                identifier=identifier,
                workspace_id=copy.workspace_id,
                session_id=copy.session_id,
                job_id=None,
                reference=tree.manifest,
                manifest=manifest,
                captured_at=tree.captured_at,
                owner_kind="replay_preview",
                owner_id=owner_id,
                repository=tree.repository,
            )
    return {
        "working_copy_id": copy.id,
        "digest": digest,
        "current_snapshot_id": identifier,
        "comparison_snapshot_id": baseline_id,
        "comparison_kind": "run_baseline" if baseline else "copy_baseline",
        "changed_paths": sorted(
            {
                path
                for item in differences
                for path in (item.path, item.old_path)
                if path is not None
            }
        ),
        "file_differences": [item.model_dump(mode="json") for item in differences],
    }
