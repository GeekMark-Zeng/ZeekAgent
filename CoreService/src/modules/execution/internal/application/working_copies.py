"""Persist workspace bindings and verified file baselines."""

import asyncio
from collections.abc import Callable
from contextlib import suppress

from pydantic import JsonValue
from sqlalchemy import insert, select

from zeekagent.config import AppSettings
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.modules.capabilities.files.api.workspace_capture import CapturedTree
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.storage.api.artifact_tables import artifacts
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.modules.storage.api.jobs import JobLease, JobService, job_row
from zeekagent.modules.storage.api.operation_tables import retention_pins
from zeekagent.modules.storage.api.transactions import Database
from zeekagent.modules.storage.api.working_copy_tables import file_snapshots, working_copies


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

    async def get(self, identifier: str) -> WorkingCopy:
        async with self.database.engine.connect() as connection:
            value = await connection.scalar(
                select(working_copies.c.snapshot_json).where(working_copies.c.id == identifier)
            )
        if value is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Working copy not found.", 404)
        return WorkingCopy.model_validate(value)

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
                        message="This repository shape uses snapshot-based change capture.",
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
