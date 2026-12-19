"""Capture immutable pipeline evidence through the existing controlled copy store."""

from contextlib import nullcontext
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import mutated_paths
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.workspace_capture import StableCapture
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.fork_anchors import (
    confirm_snapshot,
    has_container_writer,
    snapshot_epoch,
)
from zeekagent.adapters.storage.api.validation_boundaries import isolated_workspace_operations
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.working_copies import WorkingCopySettings
from zeekagent.verification.snapshot_scopes import closed_manifest

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


class PipelineSnapshots:
    def __init__(self, tools: "FileToolMiddleware") -> None:
        self.tools = tools

    async def capture_configuration(
        self, workspace_id: str, *, include_paths: tuple[str, ...] = ()
    ) -> tuple[list[str], str]:
        """Identify the workspace capture policy independently of a child's private view."""
        _, project = await self.tools.resolver.documents(workspace_id)
        patch = project.settings.get("working_copies", {})
        if not isinstance(patch, dict) or set(patch) - {"exclude"}:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Invalid capture exclusions.", 422)
        exclusions = WorkingCopySettings.model_validate(patch).exclude
        return exclusions, content_digest(
            {
                "settings": self.tools.settings.working_copies.model_dump(),
                "exclude": list(exclusions),
                **({"include_paths": list(include_paths)} if include_paths else {}),
            }
        )

    async def capture(
        self, *, fenced: bool = False, lock_held: bool = False, include_paths: tuple[str, ...] = ()
    ) -> dict[str, Any] | None:
        tools = self.tools
        if tools.configuration.workflow_parent and tools.read_view is not None:
            from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
                candidate_snapshot,
            )

            if lock_held:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Capture node evidence outside the workspace write lock.",
                    409,
                )
            snapshot = await candidate_snapshot(tools, include_paths=list(include_paths))
            return {
                key: value for key, value in snapshot.items() if key not in {"store", "manifest"}
            }
        copy = await tools.copy()
        if copy is None:
            return None
        if tools.files is None or tools.mutations is None:
            raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "The copy is not prepared.", 409)
        modern = tools.configuration.task_scope_required
        if modern:
            if fenced:
                if await tools.processes.source_writer_ids(copy.id):
                    return None
            else:
                await tools.processes.wait_writers(copy.id)
        elif fenced:
            if any(process.run_id == tools.run.id for process in tools.processes.active.values()):
                return None
        else:
            await tools.processes.wait_run(tools.run.id)
        async with nullcontext() if lock_held else tools.file_lock:
            async with tools.journal.database.engine.connect() as connection:
                # A single read view checks the effect fence. Publication checks it again.
                await connection.exec_driver_sql("BEGIN")
                if await has_container_writer(connection, copy.id):
                    return None
                readonly = (
                    await isolated_workspace_operations(connection, copy.id)
                    if modern
                    else frozenset()
                )
                epoch = (
                    await snapshot_epoch(connection, copy.id, readonly_ids=readonly)
                    if fenced
                    else 0
                )
            if epoch is None:
                return None
            exclusions, configuration_digest = await self.capture_configuration(
                copy.workspace_id, include_paths=include_paths
            )
            control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)
            paths = tuple(
                sorted(
                    set(await mutated_paths(tools.journal.database, copy.id)) | set(include_paths)
                )
            )
            store = tools.mutations.writes.store
            capture = StableCapture(
                store,
                tools.settings.working_copies,
                control,
                exclusions,
                include_empty_directories=True,
                force_include=paths,
            )
            root = tools.files.root
            identity = {
                "device": tools.files.root_identity[0],
                "inode": tools.files.root_identity[1],
            }
            tree = await owned_thread(
                lambda: capture.capture(root, identity, expected_git=copy.kind == "worktree"),
                control,
            )
            manifest = await owned_thread(lambda: store.verify(tree.manifest), control)
            identifier = "snapshot_" + content_digest(
                {
                    "run": tools.run.id,
                    "manifest": tree.manifest.digest,
                    "head": tree.repository.snapshot_head(copy.base_head),
                }
            ).removeprefix("sha256:")
            async with tools.journal.database.transaction() as transaction:
                await publish_snapshot(
                    transaction,
                    identifier=identifier,
                    workspace_id=copy.workspace_id,
                    session_id=copy.session_id,
                    job_id=None,
                    reference=tree.manifest,
                    manifest=manifest,
                    captured_at=tree.captured_at,
                    owner_kind="run",
                    owner_id=tools.run.id,
                    run_id=tools.run.id,
                    repository=tree.repository,
                )
                if fenced and not await confirm_snapshot(
                    transaction, copy.session_id, copy.id, identifier, epoch, readonly_ids=readonly
                ):
                    return None
            return {
                "snapshot_id": identifier,
                "digest": tree.manifest.digest,
                "capture_config_digest": configuration_digest,
            }

    async def manifest_reference(self, snapshot: dict[str, Any]) -> SnapshotBlob:
        async with self.tools.journal.database.engine.connect() as connection:
            saved = await connection.scalar(
                select(file_snapshots.c.snapshot_json).where(
                    file_snapshots.c.id == snapshot["snapshot_id"]
                )
            )
        if saved is None or saved["manifest"]["digest"] != snapshot["digest"]:
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Pipeline evidence is missing.", 409)
        return SnapshotBlob.model_validate(saved["manifest"])

    async def manifest(self, snapshot: dict[str, Any]) -> FileManifest:
        reference = await self.manifest_reference(snapshot)
        assert self.tools.mutations is not None
        store = self.tools.mutations.writes.store
        return await owned_thread(
            lambda: store.verify(reference),
            CaptureControl(self.tools.settings.working_copies.prepare_timeout_seconds),
        )

    async def changed(self, before: dict[str, Any], after: dict[str, Any]) -> list[str]:
        paths, _, _ = await self.difference(before, after)
        return paths

    async def evidence_current(self, item: dict[str, Any], snapshot: dict[str, Any]) -> bool:
        from zeekagent.adapters.engines.langgraph.verification.verification_reuse import (
            reusable_processes,
        )

        if item["report"]["status"] != "passed":
            return True
        identifiers = frozenset(item["report"].get("process_ids", []))
        if not identifiers:
            return True
        available = await reusable_processes(self.tools, snapshot, identifiers=identifiers)
        return identifiers <= available.keys()

    async def task_changes(self, paths: list[str]) -> list[str]:
        """Attribute effects using the journal, independently of full dependency invalidation."""
        copy = await self.tools.copy()
        if copy is None:
            return []
        recorded = set(
            await mutated_paths(
                self.tools.journal.database,
                copy.id,
                run_id=self.tools.run.id,
                invocation_id=self.tools.observer.invocation_id
                if self.tools.configuration.workflow_parent
                else None,
            )
        )
        return [path for path in paths if path in recorded]

    async def dependency_digest(self, snapshot: dict[str, Any], paths: list[str]) -> str:
        """Keep a broad identity unless every dependency has a complete captured projection."""
        if not paths:
            return str(snapshot["digest"])
        manifest = await self.manifest(snapshot)
        files = {item.path: item for item in manifest.files}
        if all(path in files for path in paths):
            # Preserve recovery identities already saved by file-only checkpoints.
            return content_digest(
                [files[path].model_dump(mode="json") for path in sorted(set(paths))]
            )
        selected = closed_manifest(manifest, sorted(set(paths)))
        if selected is None:
            return str(snapshot["digest"])
        return content_digest(selected.model_dump(mode="json"))

    async def difference(
        self, before: dict[str, Any], after: dict[str, Any]
    ) -> tuple[list[str], FileManifest, FileManifest]:
        left, right = await self.manifest(before), await self.manifest(after)
        old, new = ({item.path: item for item in manifest.files} for manifest in (left, right))
        changed_files = {path for path in old.keys() | new.keys() if old.get(path) != new.get(path)}
        paths = sorted(changed_files | (set(left.directories) ^ set(right.directories)))
        return paths, left, right
