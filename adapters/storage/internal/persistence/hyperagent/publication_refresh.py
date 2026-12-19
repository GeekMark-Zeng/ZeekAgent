"""Reconfirm a retained file against its new native verification snapshot."""

import asyncio
from typing import Any

from sqlalchemy import JSON, select, type_coerce
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.persistence.artifact_tables import (
    artifact_snapshot_id,
    artifacts,
)
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.file_snapshots import SnapshotContentStore
from zeekagent.adapters.storage.internal.persistence.fork_tables import copy_snapshot_cursors
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import latest_phase
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_membership import (
    publication_in_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import (
    publication_sources,
    publications,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    superseded_publication,
    valid_grants,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import work_items
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.runs import Run


def checked_paths(verification: dict[str, Any], run: Run) -> set[str]:
    result: set[str] = set()
    if (
        verification.get("status") != "completed"
        or verification.get("generation") != run.generation
    ):
        return result
    details = verification.get("details", {})
    for entry in details.get("reports", {}).values():
        report = entry.get("report") or {}
        if (
            not entry.get("required")
            or entry.get("stale")
            or entry.get("snapshot") != details.get("snapshot")
            or entry.get("configuration_digest") != run.config_digest
            or report.get("status") != "passed"
        ):
            continue
        for item in report.get("acceptance_items", []):
            if item.get("status") == "passed":
                result.update(item.get("dependency_paths") or ())
    return result


async def retained_file_receipts(
    service: ArtifactService, run: Run, changed: set[str]
) -> list[dict[str, Any]]:
    limit = run.execution_limit
    if not limit:
        return []
    p = publications.c
    async with service.database.engine.connect() as conn:
        await conn.exec_driver_sql("BEGIN")
        rows = (
            await conn.execute(
                select(p.id, p.version, p.path, p.digest, work_items.c.workspace_id)
                .join(work_items, work_items.c.id == p.work_item_id)
                .where(
                    p.work_item_id == limit.work_item_id,
                    work_items.c.session_id == run.session_id,
                    publication_in_plan(work_items.c.objective_id, work_items.c.input_revision),
                    superseded_publication,
                )
            )
        ).all()
        if not rows:
            return []
        phase = latest_phase("verify")
        verification = await conn.scalar(
            select(type_coerce(phase.c.phase, JSON)), {"source_run": run.id}
        )
        if not verification:
            return []
        verified = checked_paths(verification, run) - changed
        candidates = {r.path: r for r in rows if r.path in verified}
        if not candidates:
            return []
        snapshot = verification["details"]["snapshot"]
        ref = await conn.scalar(
            select(file_snapshots.c.snapshot_json["manifest"]).where(
                file_snapshots.c.id == snapshot["snapshot_id"],
                file_snapshots.c.workspace_id == rows[0].workspace_id,
            )
        )
        if not isinstance(ref, dict) or ref.get("digest") != snapshot.get("digest"):
            return []
    # The manifest is immutable and names each exact path, including files sharing the same bytes.
    try:
        tree = await asyncio.to_thread(
            SnapshotContentStore(service.blobs).read_manifest, SnapshotBlob.model_validate(ref)
        )
    except (ServiceError, ValueError, OSError):
        return []
    current = [
        (entry, candidates[entry.path])
        for entry in tree.files
        if entry.path in candidates and entry.digest == candidates[entry.path].digest
    ]
    if not current:
        return []
    doc = artifacts.c.snapshot_json
    async with service.database.engine.connect() as conn:
        handles = {
            digest: identity
            for identity, digest in await conn.execute(
                select(artifacts.c.id, doc["digest"].as_string()).where(
                    artifact_snapshot_id == snapshot["snapshot_id"],
                    doc["origin"]["snapshot_role"].as_string() == "file",
                    doc["status"].as_string() == "ready",
                    doc["digest"].as_string().in_({entry.digest for entry, _ in current}),
                )
            )
        }
    return [
        dict(
            path=entry.path,
            previous_publication=row.id,
            previous_version=row.version,
            after_snapshot_id=snapshot["snapshot_id"],
            manifest_digest=snapshot["digest"],
            after_hash=entry.digest,
            after_artifact_id=handles[entry.digest],
        )
        for entry, row in current
        if entry.digest in handles
    ]


async def refresh_authority(
    conn: AsyncConnection, run: Run, proof: dict[str, Any], snapshot: str | None
) -> tuple[dict[str, str], set[str]] | None:
    if not run.execution_limit or not snapshot or snapshot != proof.get("after_snapshot_id"):
        return None
    p, cursor, doc = publications.c, copy_snapshot_cursors.c, artifacts.c.snapshot_json
    routes = await conn.scalar(
        select(p.allowed_model_routes)
        .select_from(
            publications.join(work_items, work_items.c.id == p.work_item_id)
            .join(sessions, sessions.c.id == work_items.c.session_id)
            .join(copy_snapshot_cursors, cursor.working_copy_id == sessions.c.working_copy_id)
            .join(file_snapshots, file_snapshots.c.id == cursor.snapshot_id)
            .join(artifacts, artifact_snapshot_id == file_snapshots.c.id)
        )
        .where(
            p.id == proof.get("previous_publication"),
            p.version == proof.get("previous_version"),
            p.work_item_id == run.execution_limit.work_item_id,
            publication_in_plan(work_items.c.objective_id, work_items.c.input_revision),
            p.path == proof.get("path"),
            p.digest == proof.get("after_hash"),
            sessions.c.id == run.session_id,
            superseded_publication,
            cursor.snapshot_id == snapshot,
            cursor.effect_epoch == cursor.snapshot_epoch,
            file_snapshots.c.workspace_id == work_items.c.workspace_id,
            file_snapshots.c.snapshot_json["manifest"]["digest"].as_string()
            == proof.get("manifest_digest"),
            artifacts.c.id == proof.get("after_artifact_id"),
            doc["origin"]["snapshot_role"].as_string() == "file",
            doc["digest"].as_string() == p.digest,
            doc["status"].as_string() == "ready",
        )
    )
    if not routes:
        return None
    source = publication_sources.c
    ancestors = (
        await conn.execute(
            select(
                source.handoff_id,
                select(valid_grants.c.id)
                .where(valid_grants.c.id == source.handoff_id)
                .correlate(publication_sources)
                .exists(),
            ).where(
                source.publication_id == proof["previous_publication"],
                source.publication_version == proof["previous_version"],
            )
        )
    ).all()
    return (
        (routes, {identifier for identifier, _ in ancestors})
        if all(live for _, live in ancestors)
        else None
    )
