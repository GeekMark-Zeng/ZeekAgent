"""Bind current sessions to the original workspace; retain legacy identities for recovery."""

from pathlib import Path
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import select, update

from zeekagent.application.change_diffs import manifest_states
from zeekagent.application.jobs import JobLease
from zeekagent.application.resources import configuration_event
from zeekagent.application.working_copies import WorkingCopyService, owned_thread
from zeekagent.configuration.files import load_document
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.jobs import JobResult, WorkingCopyJobResult
from zeekagent.domain.resources import Session
from zeekagent.domain.runs import TERMINAL_STATUSES
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.working_copies import WorkingCopy, WorkingCopySettings
from zeekagent.integrations.workspace_locations import directory_status
from zeekagent.persistence.conversation_tables import sessions, workspaces
from zeekagent.persistence.run_tables import runs
from zeekagent.persistence.transactions import Transaction
from zeekagent.persistence.working_copy_tables import file_snapshots, working_copies
from zeekagent.persistence.workspace_access import workspace_busy
from zeekagent.persistence.workspace_capture import StableCapture
from zeekagent.persistence.workspace_git import CaptureControl


async def verify_workspace_identity(source: Path, expected: dict[str, int]) -> None:
    status = await directory_status(source, expected)
    if status == "changed":
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The workspace directory changed.",
            409,
            details={"workspace_status": status},
        )
    if status != "available":
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The workspace directory is missing or inaccessible.",
            409,
            details={"workspace_status": status},
        )


class WorkspaceFileService(WorkingCopyService):
    async def prepare_session(self, session: Session) -> None:
        if session.working_copy_id is None:
            return
        binding = await self.get(session.working_copy_id)
        if binding.storage_mode == "workspace":
            async with self.database.engine.connect() as connection:
                workspace = (
                    (
                        await connection.execute(
                            select(workspaces).where(workspaces.c.id == binding.workspace_id)
                        )
                    )
                    .mappings()
                    .one()
                )
            source = Path(workspace["canonical_root"])
            self.check_root(source, binding)
            await verify_workspace_identity(source, workspace["root_identity"])
            return
        async with self.database.transaction() as transaction:
            pending = await transaction.connection.scalar(
                select(runs.c.id)
                .where(runs.c.session_id == session.id, runs.c.status.not_in(TERMINAL_STATUSES))
                .limit(1)
            )
            if (
                pending
                or binding.status != "ready"
                or await workspace_busy(transaction.connection, binding.workspace_id)
            ):
                raise ServiceError(
                    ErrorCode.SESSION_BUSY,
                    "Finish or reconcile existing work before switching to workspace files.",
                    409,
                )
            workspace = (
                (
                    await transaction.connection.execute(
                        select(workspaces).where(workspaces.c.id == binding.workspace_id)
                    )
                )
                .mappings()
                .one()
            )
            saved = await transaction.connection.scalar(
                select(file_snapshots.c.snapshot_json).where(
                    file_snapshots.c.id == binding.base_snapshot_id
                )
            )
            assert isinstance(saved, dict)
            source = Path(workspace["canonical_root"])
            control = CaptureControl(self.settings.working_copies.prepare_timeout_seconds)

            def verify() -> None:
                capture = StableCapture(self.store, self.settings.working_copies, control)
                baseline = manifest_states(
                    self.store.verify(SnapshotBlob.model_validate(saved["manifest"]))
                )
                previous = Path(binding.root_path)
                identity = previous.stat()
                old_tree = capture.capture(
                    previous,
                    {"device": identity.st_dev, "inode": identity.st_ino},
                    expected_git=binding.kind == "worktree",
                )
                old = manifest_states(self.store.verify(old_tree.manifest))
                tree = capture.capture(
                    source, workspace["root_identity"], expected_git=workspace["vcs_kind"] == "git"
                )
                current = manifest_states(self.store.verify(tree.manifest))
                changed = {
                    path
                    for path in baseline.keys() | old.keys()
                    if baseline.get(path) != old.get(path)
                }
                missing = sorted(path for path in changed if current.get(path) != old.get(path))
                if missing:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Recover the historical task files into the workspace before continuing. "
                        "No files were changed.",
                        409,
                        details={
                            "legacy_root": binding.root_path,
                            "workspace_root": str(source),
                            "paths": [str(path) for path in missing],
                        },
                    )

            await owned_thread(verify, control)
            binding.root_path = str(source)
            binding.storage_mode = "workspace"
            self.check_root(source, binding)
            binding.version += 1
            binding.updated_at = utc_now()
            await transaction.update_versioned(
                working_copies,
                binding.id,
                binding.version - 1,
                {
                    "updated_at": binding.updated_at.isoformat(),
                    "snapshot_json": binding.model_dump(mode="json"),
                },
            )
            version = await transaction.update_versioned(
                sessions, session.id, session.version, {"updated_at": utc_now().isoformat()}
            )
            await configuration_event(
                transaction, "session", session.model_copy(update={"version": version})
            )

    async def allocate(
        self,
        transaction: Transaction,
        session: Session,
        *,
        source_snapshot_id: str | None = None,
        job_kind: Literal["working_copy", "fork"] = "working_copy",
        job_payload: dict[str, JsonValue] | None = None,
    ) -> str | None:
        if source_snapshot_id is not None:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "A conversation fork uses the current workspace files. "
                "It cannot restore a historical file snapshot into the shared workspace.",
                422,
            )
        identifier = await super().allocate(
            transaction, session, job_kind=job_kind, job_payload=job_payload
        )
        if identifier is None:
            return None
        root = await transaction.connection.scalar(
            select(workspaces.c.canonical_root).where(workspaces.c.id == session.workspace_id)
        )
        binding = WorkingCopy.model_validate(
            await transaction.connection.scalar(
                select(working_copies.c.snapshot_json).where(working_copies.c.id == identifier)
            )
        )
        binding.root_path = str(root)
        binding.storage_mode = "workspace"
        await transaction.connection.execute(
            update(working_copies)
            .where(working_copies.c.id == identifier)
            .values(snapshot_json=binding.model_dump(mode="json"))
        )
        return identifier

    async def execute(self, lease: JobLease) -> JobResult:
        binding = await self.get(str(lease.payload["working_copy_id"]))
        if binding.storage_mode == "managed":
            return await super().execute(lease)
        async with self.database.engine.connect() as connection:
            workspace = (
                (
                    await connection.execute(
                        select(workspaces).where(workspaces.c.id == binding.workspace_id)
                    )
                )
                .mappings()
                .one()
            )
            saved = await connection.scalar(
                select(file_snapshots.c.id).where(file_snapshots.c.id == binding.base_snapshot_id)
            )
        source = Path(workspace["canonical_root"])
        self.check_root(source, binding)
        if saved is None:
            document = await load_document(source, workspace=True)
            patch = document.settings.get("working_copies", {})
            if not isinstance(patch, dict) or set(patch) - {"exclude"}:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Projects may only add capture exclusions.", 422
                )
            project = WorkingCopySettings.model_validate(patch)
            control = CaptureControl(self.settings.working_copies.prepare_timeout_seconds)
            capture = StableCapture(
                self.store, self.settings.working_copies, control, project.exclude
            )
            tree = await owned_thread(
                lambda: capture.capture(
                    source, workspace["root_identity"], expected_git=workspace["vcs_kind"] == "git"
                ),
                control,
            )
            await self.save_baseline(lease, binding, tree)
        else:
            await verify_workspace_identity(source, workspace["root_identity"])
        return WorkingCopyJobResult(
            working_copy_id=binding.id, snapshot_id=binding.base_snapshot_id, root_path=str(source)
        )

    def check_root(self, source: Path, binding: WorkingCopy) -> None:
        data = self.settings.data_dir.resolve()
        if (
            source != Path(binding.root_path)
            or data.is_relative_to(source)
            or source.is_relative_to(data / "workspaces")
            or source.is_relative_to(data / "blobs")
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The execution directory must be the registered workspace, "
                "outside managed storage.",
                403,
            )
