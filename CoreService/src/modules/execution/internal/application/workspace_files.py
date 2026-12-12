"""Bind sessions directly to their registered workspace and capture verified baselines."""

from pathlib import Path
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import insert, select, update

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import JobResult, WorkingCopyJobResult
from zeekagent.domain.resources import Session
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.working_copies import WorkingCopy, WorkingCopySettings
from zeekagent.modules.capabilities.files.api.files import load_document
from zeekagent.modules.capabilities.files.api.workspace_capture import StableCapture
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.files.api.workspace_locations import directory_status
from zeekagent.modules.execution.internal.application.working_copies import (
    WorkingCopyService,
    owned_thread,
)
from zeekagent.modules.storage.api.conversation_tables import sessions, workspaces
from zeekagent.modules.storage.api.jobs import JobLease
from zeekagent.modules.storage.api.transactions import Transaction
from zeekagent.modules.storage.api.working_copy_tables import file_snapshots, working_copies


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

    async def allocate(
        self,
        transaction: Transaction,
        session: Session,
        *,
        job_kind: Literal["working_copy", "fork"] = "working_copy",
        job_payload: dict[str, JsonValue] | None = None,
    ) -> str | None:
        if session.workspace_id is None:
            return None
        root = await transaction.connection.scalar(
            select(workspaces.c.canonical_root).where(workspaces.c.id == session.workspace_id)
        )
        identifier = new_id("copy")
        snapshot_id = new_id("snapshot")
        accepted = await self.jobs.enqueue_in_transaction(
            transaction,
            job_kind,
            {**(job_payload or {}), "session_id": session.id, "working_copy_id": identifier},
            recovery_policy="restart",
        )
        now = utc_now()
        binding = WorkingCopy(
            id=identifier,
            created_at=now,
            updated_at=now,
            workspace_id=session.workspace_id,
            session_id=session.id,
            root_path=str(root),
            kind="snapshot",
            base_snapshot_id=snapshot_id,
            initial_snapshot_id=snapshot_id,
            job_id=str(accepted.body["job_id"]),
        )
        await transaction.connection.execute(
            insert(working_copies).values(
                id=identifier,
                version=1,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
                workspace_id=session.workspace_id,
                session_id=session.id,
                job_id=binding.job_id,
                status=binding.status,
                snapshot_json=binding.model_dump(mode="json"),
            )
        )
        await transaction.connection.execute(
            update(sessions).where(sessions.c.id == session.id).values(working_copy_id=identifier)
        )
        return identifier

    async def execute(self, lease: JobLease) -> JobResult:
        binding = await self.get(str(lease.payload["working_copy_id"]))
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
