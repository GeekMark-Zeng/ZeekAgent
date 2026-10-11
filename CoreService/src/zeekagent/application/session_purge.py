"""Journal session reclamation before touching checkpoints or managed filesystem data."""

import asyncio
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, delete, select, text, update

from zeekagent.application.jobs import JobLease
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.jobs import SessionDeleteJobResult
from zeekagent.domain.serialization import canonical_json
from zeekagent.persistence import conversation_tables as history
from zeekagent.persistence.artifact_tables import artifacts
from zeekagent.persistence.file_snapshots import SnapshotContentStore
from zeekagent.persistence.job_tables import jobs
from zeekagent.persistence.lifecycle_files import remove_copy
from zeekagent.persistence.lifecycle_records import (
    delete_rows,
    invalidate_pages,
    owned_records,
    require_idle,
    retire_replays,
    strings,
)
from zeekagent.persistence.operation_tables import retention_pins
from zeekagent.persistence.tables import events, idempotency, metadata
from zeekagent.persistence.transactions import Transaction
from zeekagent.persistence.working_copy_tables import file_snapshots

if TYPE_CHECKING:
    from zeekagent.application.resource_lifecycle import ResourceLifecycle


async def retained_references(transaction: Transaction) -> set[str]:
    """Include immutable versions, frozen previews and non-FK references in the root set."""
    roots: set[str] = set()
    for table in metadata.sorted_tables:
        if table.name in {artifacts.name, file_snapshots.name, events.name, idempotency.name}:
            continue
        columns = [
            c
            for c in table.c
            if isinstance(c.type, JSON)
            or c.name
            in {"snapshot_id", "artifact_id", "target_id", "source_snapshot_id", "base_snapshot_id"}
        ]
        if not columns:
            continue
        query = select(*columns)
        if table.name == retention_pins.name:
            query = query.where(retention_pins.c.owner_kind != "snapshot")
        if table.name == jobs.name:
            query = query.where(jobs.c.kind != "session_delete")
        async for row in await transaction.connection.stream(query):
            roots.update(strings(tuple(row)))
    return roots


async def purge_messages(transaction: Transaction, session_id: str) -> tuple[int, int]:
    candidates = set(
        (
            await transaction.connection.execute(
                select(history.session_messages.c.message_id).where(
                    history.session_messages.c.session_id == session_id
                )
            )
        ).scalars()
    )
    candidates.update(
        (
            await transaction.connection.execute(
                select(history.messages.c.id).where(
                    history.messages.c.owner_session_id == session_id
                )
            )
        ).scalars()
    )
    await transaction.connection.execute(
        delete(history.session_messages).where(history.session_messages.c.session_id == session_id)
    )
    # FTS5 does not index these metadata columns. Resolve row IDs once, then delete
    # by its indexed rowid instead of rescanning the entire history for each version.
    indexed: dict[str, list[tuple[int, int]]] = {}
    if candidates:
        for rowid, message_id, version in await transaction.connection.execute(
            text(
                "SELECT rowid, message_id, version FROM zeek_message_search "
                "WHERE message_id IN (SELECT value FROM json_each(:ids))"
            ),
            {"ids": canonical_json(sorted(candidates))},
        ):
            indexed.setdefault(message_id, []).append((rowid, version))
    obsolete: list[int] = []
    deleted = retained = 0
    for identifier in candidates:
        current = (
            (
                await transaction.connection.execute(
                    select(history.messages).where(history.messages.c.id == identifier)
                )
            )
            .mappings()
            .one()
        )
        versions = {
            row or current["version"]
            for row in (
                await transaction.connection.execute(
                    select(history.session_messages.c.frozen_version).where(
                        history.session_messages.c.message_id == identifier
                    )
                )
            ).scalars()
        }
        pinned = (
            await transaction.connection.execute(
                select(retention_pins.c.target_id).where(
                    retention_pins.c.target_kind == "message_version",
                    retention_pins.c.target_id.startswith(identifier + ":"),
                )
            )
        ).scalars()
        versions.update(int(value.rsplit(":", 1)[1]) for value in pinned)
        await transaction.connection.execute(
            delete(history.message_versions).where(
                history.message_versions.c.message_id == identifier,
                history.message_versions.c.version.not_in(versions),
            )
        )
        obsolete.extend(
            rowid for rowid, version in indexed.get(identifier, []) if version not in versions
        )
        if versions:
            retained += 1
            value = await transaction.connection.scalar(
                select(history.message_versions.c.snapshot_json).where(
                    history.message_versions.c.message_id == identifier,
                    history.message_versions.c.version == max(versions),
                )
            )
            assert isinstance(value, dict)
            await transaction.connection.execute(
                update(history.messages)
                .where(history.messages.c.id == identifier)
                .values(
                    version=max(versions),
                    content_json=value["content_blocks"],
                    content_digest=value["content_digest"],
                    source_ids=value["source_ids"],
                )
            )
        else:
            await transaction.connection.execute(
                delete(history.messages).where(history.messages.c.id == identifier)
            )
            deleted += 1
    for offset in range(0, len(obsolete), 1000):
        await transaction.connection.execute(
            text(
                "DELETE FROM zeek_message_search "
                "WHERE rowid IN (SELECT value FROM json_each(:rows))"
            ),
            {"rows": canonical_json([rowid for rowid in obsolete[offset : offset + 1000]])},
        )
    return deleted, retained


async def prepare_cleanup(service: "ResourceLifecycle", lease: JobLease) -> dict[str, Any]:
    identifier = str(lease.payload["session_id"])
    async with service.database.transaction() as transaction:
        payload = await transaction.connection.scalar(
            select(jobs.c.payload_json).where(jobs.c.id == lease.job.id)
        )
        assert isinstance(payload, dict)
        if payload.get("cleanup") is not None:
            return dict(payload["cleanup"])
        records = await owned_records(transaction, [identifier])
        require_idle(records, excluded_job=lease.job.id)
        records[jobs.name] = [
            row for row in records.get(jobs.name, []) if row["id"] != lease.job.id
        ]
        owned_ids = {identifier}
        for rows in records.values():
            owned_ids.update(row["id"] for row in rows if "id" in row)
        references = strings(records)
        for message in (
            await transaction.connection.execute(
                select(history.message_versions.c.snapshot_json).where(
                    history.message_versions.c.message_id.in_(
                        select(history.session_messages.c.message_id).where(
                            history.session_messages.c.session_id == identifier
                        )
                    )
                )
            )
        ).scalars():
            references.update(strings(message))
        copies = []
        for row in records.get("zeek_working_copies", []):
            workspace = (
                (
                    await transaction.connection.execute(
                        select(history.workspaces).where(
                            history.workspaces.c.id == row["workspace_id"]
                        )
                    )
                )
                .mappings()
                .one()
            )
            copies.append(
                {
                    "id": row["id"],
                    "workspace_id": row["workspace_id"],
                    "source_root": workspace["canonical_root"],
                    "source_identity": workspace["root_identity"],
                }
            )
        await transaction.connection.execute(
            delete(retention_pins).where(retention_pins.c.owner_id.in_(owned_ids))
        )
        await invalidate_pages(transaction)
        await transaction.connection.execute(
            delete(events).where(
                (events.c.session_id == identifier)
                | events.c.job_id.in_(owned_ids)
                | events.c.run_id.in_(owned_ids),
                events.c.type != "configuration.changed",
            )
        )
        await retire_replays(transaction, owned_ids)
        # Remove leaves first; turns and messages need their own shared-reference handling.
        for table in reversed(metadata.sorted_tables):
            if table.name in {history.sessions.name, history.turns.name}:
                continue
            await delete_rows(transaction, table, records.get(table.name, []))
        deleted, shared = await purge_messages(transaction, identifier)
        turn_ids = [row["id"] for row in records.get(history.turns.name, [])]
        await transaction.connection.execute(
            delete(history.turns).where(
                history.turns.c.id.in_(turn_ids),
                ~select(history.messages.c.id)
                .where(history.messages.c.turn_id == history.turns.c.id)
                .exists(),
            )
        )
        await transaction.connection.execute(
            update(history.turns)
            .where(history.turns.c.id.in_(turn_ids))
            .values(input_json={"content_blocks": [], "attachments": []}, effective_run_id=None)
        )
        await transaction.connection.execute(
            update(history.sessions)
            .where(history.sessions.c.id == identifier)
            .values(
                title="Deleted session", model_ref=None, working_copy_id=None, active_run_id=None
            )
        )
        roots = await retained_references(transaction)
        artifact_rows = [
            dict(row)
            for row in (await transaction.connection.execute(select(artifacts))).mappings()
        ]
        snapshot_rows = [
            dict(row)
            for row in (await transaction.connection.execute(select(file_snapshots))).mappings()
        ]
        candidates = {
            row["id"]
            for row in artifact_rows
            if row["id"] in references
            or owned_ids.intersection(strings(row["snapshot_json"].get("origin", {})))
        }
        candidate_snapshots = {row["id"] for row in snapshot_rows if row["id"] in references}
        candidate_snapshots.update(
            row["snapshot_json"].get("origin", {}).get("snapshot_id")
            for row in artifact_rows
            if row["id"] in candidates
        )
        # Snapshot-owned pins are internal edges, not independent retention roots.
        snapshot_pins = (
            (
                await transaction.connection.execute(
                    select(retention_pins).where(
                        retention_pins.c.owner_kind == "snapshot",
                        retention_pins.c.owner_id.in_(candidate_snapshots),
                    )
                )
            )
            .mappings()
            .all()
        )
        kept = (
            {row["id"] for row in artifact_rows if row["id"] not in candidates}
            | {row["id"] for row in snapshot_rows if row["id"] not in candidate_snapshots}
            | roots
        )
        changed = True
        while changed:
            previous = len(kept)
            for row in artifact_rows + snapshot_rows:
                if row["id"] in kept:
                    kept.update(strings(row["snapshot_json"]))
            for pin in snapshot_pins:
                if pin["owner_id"] in kept:
                    kept.add(pin["target_id"])
            changed = len(kept) != previous
        removed_artifacts = [
            row for row in artifact_rows if row["id"] in candidates and row["id"] not in kept
        ]
        removed_snapshots = [
            row
            for row in snapshot_rows
            if row["id"] in candidate_snapshots and row["id"] not in kept
        ]
        removed_ids = {row["id"] for row in removed_artifacts + removed_snapshots}
        await transaction.connection.execute(
            delete(retention_pins).where(
                retention_pins.c.owner_id.in_(removed_ids)
                | retention_pins.c.target_id.in_(removed_ids)
            )
        )
        await delete_rows(transaction, artifacts, removed_artifacts)
        await delete_rows(transaction, file_snapshots, removed_snapshots)
        # Remove private configuration snapshots only after their last run disappears.
        configs = metadata.tables["zeek_config_snapshots"]
        await transaction.connection.execute(
            delete(configs).where(
                configs.c.id.in_(references),
                ~select(metadata.tables["zeek_runs"].c.id)
                .where(metadata.tables["zeek_runs"].c.config_snapshot_id == configs.c.id)
                .exists(),
            )
        )
        blobs = {row["snapshot_json"]["digest"] for row in removed_artifacts}
        for row in removed_snapshots:
            manifest = row["snapshot_json"]["manifest"]
            blobs.add(manifest["digest"])
            store = SnapshotContentStore(service.artifacts.blobs)
            blobs.update(
                item.digest
                for item in store.read_manifest(SnapshotBlob.model_validate(manifest)).files
            )
        result = SessionDeleteJobResult(
            session_id=identifier,
            deleted_messages=deleted,
            retained_shared_messages=shared,
            deleted_artifacts=len(removed_artifacts),
            deleted_snapshots=len(removed_snapshots),
            deleted_working_copies=len(copies),
        )
        plan = {
            "result": result.model_dump(mode="json"),
            "copies": copies,
            "blobs": sorted(blobs),
            "threads": [row["thread_id"] for row in records.get("zeek_graph_threads", [])],
        }
        await transaction.connection.execute(
            update(jobs)
            .where(jobs.c.id == lease.job.id)
            .values(payload_json={**payload, "cleanup": plan})
        )
        return plan


async def purge_session(service: "ResourceLifecycle", lease: JobLease) -> SessionDeleteJobResult:
    plan = await prepare_cleanup(service, lease)
    for thread_id in plan["threads"]:
        await service.saver.adelete_thread(thread_id)
    for copy in plan["copies"]:
        task = asyncio.create_task(asyncio.to_thread(remove_copy, service.settings.data_dir, copy))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            await task
            raise
    async with service.database.transaction() as transaction:
        roots = await retained_references(transaction)
        for value in (
            await transaction.connection.execute(select(artifacts.c.snapshot_json))
        ).scalars():
            roots.add(value["digest"])
        for value in (
            await transaction.connection.execute(select(file_snapshots.c.snapshot_json))
        ).scalars():
            manifest = SnapshotBlob.model_validate(value["manifest"])
            roots.add(manifest.digest)
            roots.update(
                item.digest
                for item in SnapshotContentStore(service.artifacts.blobs)
                .read_manifest(manifest)
                .files
            )
        reclaimed = 0
        for digest in plan["blobs"]:
            if digest not in roots:
                service.artifacts.blobs.remove(digest)
                reclaimed += 1
        result = SessionDeleteJobResult.model_validate(plan["result"])
        result.deleted_blobs = reclaimed
        return result
