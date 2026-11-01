"""Publish verified content references and protect their artifact dependencies."""

from datetime import datetime

from sqlalchemy import insert, select

from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.modules.capabilities.files.api.workspace_git import Repository
from zeekagent.modules.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.modules.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.modules.storage.internal.persistence.transactions import Transaction
from zeekagent.modules.storage.internal.persistence.working_copy_tables import file_snapshots


async def publish_snapshot(
    transaction: Transaction,
    *,
    identifier: str,
    workspace_id: str,
    session_id: str,
    job_id: str | None,
    reference: SnapshotBlob,
    manifest: FileManifest,
    captured_at: datetime,
    owner_kind: str,
    owner_id: str,
    run_id: str | None = None,
    preferred_path: str | None = None,
    repository: Repository | None = None,
) -> dict[str, str] | None:
    """Return digest-to-artifact handles for fresh publication, or None for an existing snapshot.

    Callers that need a fresh receipt can use the handles created in this transaction
    instead of searching the entire artifact history. Existing snapshots keep their
    original artifacts; recovery callers may resolve those stored references as before.
    """
    existing = await transaction.connection.scalar(
        select(file_snapshots.c.snapshot_json).where(file_snapshots.c.id == identifier)
    )
    if existing is not None:
        if existing["manifest"] != reference.model_dump(mode="json"):
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The snapshot identity changed.", 409)
        return None
    await transaction.connection.execute(
        insert(file_snapshots).values(
            id=identifier,
            workspace_id=workspace_id,
            created_at=captured_at.isoformat(),
            snapshot_json={
                "manifest": reference.model_dump(mode="json"),
                "kind": repository.kind if repository else "snapshot",
                "head": repository.head if repository else None,
                "diagnostic": repository.diagnostic if repository else None,
                "captured_at": captured_at.isoformat(),
            },
        )
    )
    sources: dict[str, tuple[SnapshotBlob, str]] = {
        entry.digest: (entry, entry.path) for entry in manifest.files
    }
    for entry in manifest.files:
        if entry.path == preferred_path:
            sources[entry.digest] = (entry, entry.path)
            break
    sources[reference.digest] = (reference, "manifest.json")
    now = utc_now()
    artifact_rows, pins = [], []
    handles = {}
    for blob, name in sources.values():
        artifact_id = new_id("artifact")
        handles[blob.digest] = artifact_id
        artifact = Artifact(
            id=artifact_id,
            created_at=now,
            updated_at=now,
            digest=blob.digest,
            byte_length=blob.byte_length,
            filename=name,
            media_type="application/octet-stream",
            status="ready",
            content_url=f"/api/v1/artifacts/{artifact_id}/content",
            origin={
                "kind": "snapshot",
                "snapshot_id": identifier,
                "snapshot_role": "manifest" if blob.digest == reference.digest else "file",
                "session_id": session_id,
                "job_id": job_id,
                "run_id": run_id,
            },
        )
        artifact_rows.append({"id": artifact_id, "snapshot_json": artifact.model_dump(mode="json")})
        pins.append(
            {
                "target_kind": "artifact",
                "target_id": artifact_id,
                "owner_kind": "snapshot",
                "owner_id": identifier,
                "reason": "Immutable snapshot content",
            }
        )
        if len(artifact_rows) >= 500:
            await transaction.connection.execute(insert(artifacts), artifact_rows)
            await transaction.connection.execute(insert(retention_pins), pins)
            artifact_rows, pins = [], []
    if artifact_rows:
        await transaction.connection.execute(insert(artifacts), artifact_rows)
        await transaction.connection.execute(insert(retention_pins), pins)
    await transaction.connection.execute(
        insert(retention_pins).values(
            target_kind="snapshot",
            target_id=identifier,
            owner_kind=owner_kind,
            owner_id=owner_id,
            reason="Immutable review dependency",
        )
    )
    return handles
