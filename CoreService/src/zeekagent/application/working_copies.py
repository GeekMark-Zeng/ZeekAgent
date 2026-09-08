"""Prepare independent session copies through recoverable service-owned jobs."""

import asyncio
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import insert, select, update

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.jobs import JobLease, JobService, job_row
from zeekagent.config import AppSettings
from zeekagent.configuration.files import load_document
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.jobs import JobResult, WorkingCopyJobResult
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.resources import Session
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.working_copies import WorkingCopy, WorkingCopySettings
from zeekagent.persistence.artifact_tables import artifacts
from zeekagent.persistence.conversation_tables import sessions, workspaces
from zeekagent.persistence.file_snapshots import SnapshotContentStore
from zeekagent.persistence.operation_tables import retention_pins
from zeekagent.persistence.transactions import Database, Transaction
from zeekagent.persistence.working_copy_tables import file_snapshots, working_copies
from zeekagent.persistence.workspace_capture import CapturedTree, StableCapture
from zeekagent.persistence.workspace_git import CaptureControl, Repository
from zeekagent.persistence.workspace_materialize import materialize


async def owned_thread[T](function: Callable[[], T], control: CaptureControl) -> T:
    task = asyncio.create_task(asyncio.to_thread(function))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        control.stop.set()
        # Do not requeue a job while its filesystem worker can still write.
        with suppress(Exception):
            await task
        raise


class WorkingCopyService:
    def __init__(
        self,
        database: Database,
        settings: AppSettings,
        jobs: JobService,
        artifact_service: ArtifactService,
    ) -> None:
        self.database = database
        self.settings = settings
        self.jobs = jobs
        self.artifacts = artifact_service
        self.store = SnapshotContentStore(artifact_service.blobs)

    async def allocate(
        self,
        transaction: Transaction,
        session: Session,
        *,
        source_snapshot_id: str | None = None,
        job_kind: Literal["working_copy", "fork"] = "working_copy",
        job_payload: dict[str, JsonValue] | None = None,
    ) -> str | None:
        if session.workspace_id is None:
            return None
        identifier = new_id("copy")
        snapshot_id = source_snapshot_id or new_id("snapshot")
        saved = None
        if source_snapshot_id is not None:
            saved = await transaction.connection.scalar(
                select(file_snapshots.c.snapshot_json).where(
                    file_snapshots.c.id == source_snapshot_id,
                    file_snapshots.c.workspace_id == session.workspace_id,
                )
            )
            if saved is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The selected snapshot is unavailable.", 409
                )
        accepted = await self.jobs.enqueue_in_transaction(
            transaction,
            job_kind,
            {**(job_payload or {}), "working_copy_id": identifier},
            recovery_policy="restart",
        )
        now = utc_now()
        copy = WorkingCopy(
            id=identifier,
            created_at=now,
            updated_at=now,
            workspace_id=session.workspace_id,
            session_id=session.id,
            root_path=str(
                self.settings.data_dir / "workspaces" / session.workspace_id / "copies" / identifier
            ),
            kind=saved["kind"] if saved is not None else "snapshot",
            base_head=saved["head"] if saved is not None else None,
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
                job_id=copy.job_id,
                status=copy.status,
                snapshot_json=copy.model_dump(mode="json"),
            )
        )
        await transaction.connection.execute(
            update(sessions).where(sessions.c.id == session.id).values(working_copy_id=identifier)
        )
        if saved is not None:
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="snapshot",
                    target_id=snapshot_id,
                    owner_kind="working_copy",
                    owner_id=identifier,
                    reason="Fork initial and review baseline",
                )
            )
        return identifier

    async def get(self, identifier: str) -> WorkingCopy:
        async with self.database.engine.connect() as connection:
            value = await connection.scalar(
                select(working_copies.c.snapshot_json).where(working_copies.c.id == identifier)
            )
        if value is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Working copy not found.", 404)
        return WorkingCopy.model_validate(value)

    async def prepare_legacy_sessions(self) -> None:
        from zeekagent.application.resources import configuration_event, session_record

        async with self.database.transaction() as transaction:
            rows = (
                (
                    await transaction.connection.execute(
                        select(sessions).where(
                            sessions.c.workspace_id.is_not(None),
                            sessions.c.working_copy_id.is_(None),
                            sessions.c.archived_at.is_(None),
                        )
                    )
                )
                .mappings()
                .all()
            )
            for row in rows:
                session = session_record(row)
                session.working_copy_id = await self.allocate(transaction, session)
                await transaction.update_versioned(
                    sessions, session.id, session.version, {"updated_at": utc_now().isoformat()}
                )
                session.version += 1
                await configuration_event(transaction, "session", session)

    async def execute(self, lease: JobLease) -> JobResult:
        copy = await self.get(str(lease.payload["working_copy_id"]))
        async with self.database.engine.connect() as connection:
            workspace = (
                (
                    await connection.execute(
                        select(workspaces).where(workspaces.c.id == copy.workspace_id)
                    )
                )
                .mappings()
                .one()
            )
            saved = await connection.scalar(
                select(file_snapshots.c.snapshot_json).where(
                    file_snapshots.c.id == copy.base_snapshot_id
                )
            )
        control = CaptureControl(self.settings.working_copies.prepare_timeout_seconds)
        source = Path(workspace["canonical_root"])
        if self.settings.data_dir.is_relative_to(source):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The workspace cannot contain the service data directory.",
                409,
            )
        if saved is None:
            document = await load_document(source, workspace=True)
            patch = document.settings.get("working_copies", {})
            if not isinstance(patch, dict) or set(patch) - {"exclude"}:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Projects may only add working copy exclusions.", 422
                )
            project = WorkingCopySettings.model_validate(patch)
            capture = StableCapture(
                self.store, self.settings.working_copies, control, project.exclude
            )
            tree = await owned_thread(
                lambda: capture.capture(
                    source, workspace["root_identity"], expected_git=workspace["vcs_kind"] == "git"
                ),
                control,
            )
            await self.save_baseline(lease, copy, tree)
        else:
            tree = CapturedTree(
                SnapshotBlob.model_validate(saved["manifest"]),
                Repository(saved["kind"], saved["head"], saved["diagnostic"]),
                datetime.fromisoformat(saved["captured_at"]),
            )
        target = (
            self.settings.data_dir
            / "workspaces"
            / copy.workspace_id
            / "copies"
            / copy.id
            / new_id("attempt")
        )
        await owned_thread(
            lambda: materialize(
                source,
                target,
                self.settings.data_dir,
                tree.manifest,
                tree.repository,
                self.store,
                control,
                workspace["root_identity"],
            ),
            control,
        )
        return WorkingCopyJobResult(
            working_copy_id=copy.id, snapshot_id=copy.base_snapshot_id, root_path=str(target)
        )

    async def save_baseline(self, lease: JobLease, copy: WorkingCopy, tree: CapturedTree) -> None:
        manifest = await asyncio.to_thread(self.store.verify, tree.manifest)
        sources: dict[str, tuple[SnapshotBlob, str]] = {
            entry.digest: (entry, entry.path) for entry in manifest.files
        }
        sources[tree.manifest.digest] = (tree.manifest, "manifest.json")
        now = utc_now()
        artifact_rows = []
        pins = []
        for blob, filename in sources.values():
            artifact_id = new_id("artifact")
            artifact = Artifact(
                id=artifact_id,
                created_at=now,
                updated_at=now,
                digest=blob.digest,
                byte_length=blob.byte_length,
                filename=filename,
                media_type="application/octet-stream",
                status="ready",
                content_url=f"/api/v1/artifacts/{artifact_id}/content",
                origin={
                    "kind": "snapshot",
                    "snapshot_id": copy.base_snapshot_id,
                    "session_id": copy.session_id,
                    "job_id": lease.job.id,
                },
            )
            artifact_rows.append(
                {"id": artifact_id, "snapshot_json": artifact.model_dump(mode="json")}
            )
            pins.append(
                {
                    "target_kind": "artifact",
                    "target_id": artifact_id,
                    "owner_kind": "snapshot",
                    "owner_id": copy.base_snapshot_id,
                    "reason": "Immutable file snapshot content",
                }
            )
        payload: dict[str, JsonValue] = {
            "manifest": tree.manifest.model_dump(mode="json"),
            "kind": tree.repository.kind,
            "head": tree.repository.head,
            "diagnostic": tree.repository.diagnostic,
            "captured_at": tree.captured_at.isoformat(),
        }
        async with self.database.transaction() as transaction:
            owner = await job_row(transaction, lease.job.id)
            if owner["worker_token"] != lease.token or owner["status"] != "running":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The copy worker lost ownership.", 409
                )
            await transaction.connection.execute(
                insert(file_snapshots).values(
                    id=copy.base_snapshot_id,
                    workspace_id=copy.workspace_id,
                    created_at=tree.captured_at.isoformat(),
                    snapshot_json=payload,
                )
            )
            for offset in range(0, len(artifact_rows), 500):
                await transaction.connection.execute(
                    insert(artifacts), artifact_rows[offset : offset + 500]
                )
                await transaction.connection.execute(
                    insert(retention_pins), pins[offset : offset + 500]
                )
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="snapshot",
                    target_id=copy.base_snapshot_id,
                    owner_kind="working_copy",
                    owner_id=copy.id,
                    reason="Working copy baseline",
                )
            )
            current = WorkingCopy.model_validate(
                await transaction.connection.scalar(
                    select(working_copies.c.snapshot_json).where(working_copies.c.id == copy.id)
                )
            )
            current.version += 1
            current.updated_at = utc_now()
            current.kind = tree.repository.kind
            current.base_head = tree.repository.head
            current.captured_at = tree.captured_at
            if tree.repository.diagnostic:
                current.diagnostics = [
                    Diagnostic(
                        code=tree.repository.diagnostic,
                        message="This repository shape uses a snapshot copy.",
                        severity="info",
                    )
                ]
            await transaction.update_versioned(
                working_copies,
                copy.id,
                current.version - 1,
                {
                    "updated_at": current.updated_at.isoformat(),
                    "snapshot_json": current.model_dump(mode="json"),
                },
            )
