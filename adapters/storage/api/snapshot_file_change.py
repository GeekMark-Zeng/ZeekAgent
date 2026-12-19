"""Resolve a file change against two immutable snapshots published for one session."""

import asyncio
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.adapters.storage.api.resource_scope import require_session
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.adapters.storage.internal.persistence.artifact_tables import (
    artifact_snapshot_id,
    artifacts,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob, SnapshotFile


async def fill_snapshot_handles(connection: AsyncConnection, files: list[dict[str, Any]]) -> None:
    missing = []
    for item in files:
        for side in ("before", "after"):
            key = f"{side}_artifact_id"
            if item.get(key):
                continue
            item[key] = None
            snapshot, digest = item.get(f"{side}_snapshot_id"), item.get(f"{side}_hash")
            if isinstance(snapshot, str) and isinstance(digest, str):
                missing.append((item, key, snapshot, digest))
    if not missing:
        return
    stored_digest = artifacts.c.snapshot_json["digest"].as_string()
    rows = await connection.execute(
        select(artifact_snapshot_id, stored_digest, artifacts.c.id).where(
            artifact_snapshot_id.in_({snapshot for _, _, snapshot, _ in missing}),
            stored_digest.in_({digest for _, _, _, digest in missing}),
        )
    )
    handles = {(snapshot, digest): identifier for snapshot, digest, identifier in rows}
    for item, key, snapshot, digest in missing:
        item[key] = handles.get((snapshot, digest))


def _snapshot_ref(value: object) -> tuple[str, str] | None:
    if isinstance(value, dict):
        identifier, digest = value.get("snapshot_id"), value.get("digest")
        if isinstance(identifier, str) and isinstance(digest, str):
            return identifier, digest
    return None


async def snapshot_file_change(
    service: ArtifactService, session_id: str, path: str, baseline_ref: object, verified_ref: object
) -> dict[str, Any]:
    unavailable = {"omitted_reason": "snapshot_unavailable"}
    baseline = _snapshot_ref(baseline_ref)
    verified = _snapshot_ref(verified_ref)
    if baseline is None or verified is None:
        return unavailable
    refs = (baseline, verified)
    ids = [identifier for identifier, _ in refs]
    origin = artifacts.c.snapshot_json["origin"]
    digest = artifacts.c.snapshot_json["digest"].as_string()
    owned_artifacts = select(artifact_snapshot_id, digest, artifacts.c.id).where(
        artifact_snapshot_id.in_(ids),
        origin["session_id"].as_string() == session_id,
        artifacts.c.snapshot_json["status"].as_string() == "ready",
    )
    async with service.database.engine.connect() as conn:
        session = await require_session(conn, session_id)
        snapshots = dict(
            (
                await conn.execute(
                    select(file_snapshots.c.id, file_snapshots.c.snapshot_json).where(
                        file_snapshots.c.workspace_id == session["workspace_id"],
                        file_snapshots.c.id.in_(ids),
                    )
                )
            )
            .tuples()
            .all()
        )
        published = {
            (identifier, checksum)
            for identifier, checksum, _ in await conn.execute(
                owned_artifacts.where(origin["snapshot_role"].as_string() == "manifest")
            )
        }
    manifests = []
    for identifier, checksum in refs:
        if (identifier, checksum) not in published:
            return unavailable
        try:
            manifest = SnapshotBlob.model_validate(snapshots.get(identifier, {}).get("manifest"))
        except ValidationError:
            return unavailable
        if manifest.digest != checksum:
            return unavailable
        manifests.append(manifest)
    store = SnapshotContentStore(service.blobs)

    def entry(reference: SnapshotBlob) -> tuple[SnapshotFile | None, bool]:
        tree = store.read_manifest(reference)
        return next(
            (item for item in tree.files if item.path == path), None
        ), path in tree.directories

    try:
        if baseline == verified:
            before, before_dir = after, after_dir = await asyncio.to_thread(entry, manifests[0])
        else:
            (before, before_dir), (after, after_dir) = await asyncio.to_thread(
                lambda: [entry(manifest) for manifest in manifests]
            )
    except (ServiceError, OSError):
        return unavailable
    if not before and not after:
        return {"omitted_reason": "metadata_only"} if before_dir or after_dir else unavailable
    async with service.database.engine.connect() as conn:
        handles = {
            (identifier, checksum): handle
            for identifier, checksum, handle in await conn.execute(
                owned_artifacts.where(
                    origin["snapshot_role"].as_string() == "file",
                    digest.in_([item.digest for item in (before, after) if item]),
                )
            )
        }
    result: dict[str, Any] = {
        "kind": "add" if before is None else "delete" if after is None else "modify"
    }
    for side, identifier, item in zip(("before", "after"), ids, (before, after), strict=True):
        if item:
            result[side + "_hash"] = item.digest
            result[side + "_artifact_id"] = handles.get((identifier, item.digest))
    return result
