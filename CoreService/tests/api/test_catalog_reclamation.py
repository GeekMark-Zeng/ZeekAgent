"""Catalog reclamation bounds exclusive database work while preserving shared references."""

import pytest
from sqlalchemy import event, func, insert, select, text

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_artifacts import upload
from tests.api.test_resource_lifecycle import finish_delete, remove, seed
from tests.api.test_working_copies import create_session, finish_copy
from zeekagent.modules.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.modules.storage.internal.persistence.database_schema import initialize_schema
from zeekagent.modules.storage.internal.persistence.fork_tables import fork_anchors
from zeekagent.modules.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.modules.storage.internal.persistence.working_copy_tables import file_snapshots


async def test_private_pin_cleanup_rediscovers_uncommitted_keys_after_interruption(
    app, client, monkeypatch
):
    from zeekagent.modules.service.internal.application import session_cleanup_batches as batches

    removed = await seed(client, "private-pins")
    retained = await seed(client, "retained-pins")
    database = app.state.connections.business
    async with database.transaction() as transaction:
        await transaction.connection.execute(
            insert(retention_pins),
            [
                {
                    "owner_kind": "session",
                    "owner_id": removed["id"] if index < 500 else retained["id"],
                    "target_kind": "artifact",
                    "target_id": f"pin-target-{index}",
                    "reason": "Session-owned reference",
                }
                for index in range(501)
            ],
        )
    accepted = await remove(client, removed["id"])
    lease = await app.state.jobs.claim_next({"session_delete"})
    assert lease is not None
    original = batches.delete_rows
    calls = 0

    async def interrupted(transaction, table, rows):
        nonlocal calls
        await original(transaction, table, rows)
        if table is retention_pins:
            calls += 1
            if calls == 2:
                raise OSError("Interrupted private pin batch")

    monkeypatch.setattr(batches, "delete_rows", interrupted)
    with pytest.raises(OSError, match="Interrupted private pin batch"):
        await app.state.lifecycle.execute(lease)
    await app.state.jobs.finish(lease, "failed")
    async with database.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(retention_pins)) == 373
    monkeypatch.setattr(batches, "delete_rows", original)
    job = await app.state.jobs.get(accepted.json()["job_id"])
    resumed = await client.post(
        f"/api/v1/jobs/{job.id}/resume",
        json={"expected_version": job.version},
        headers={"If-Match": f'"{job.version}"', "Idempotency-Key": "resume-private-pins"},
    )
    assert resumed.status_code == 202, resumed.text
    assert (await finish_delete(app)).status == "succeeded"
    async with database.engine.connect() as connection:
        assert (await connection.execute(select(retention_pins.c.owner_id))).scalars().all() == [
            retained["id"]
        ]


@pytest.mark.parametrize(
    "anchor_count,pin_count", [(15000, 30000), (1, 180000)], ids=["forks", "pins"]
)
async def test_catalog_commit_work_is_bounded_after_existing_database_initialization(
    app, client, tmp_path, anchor_count, pin_count
):
    root = tmp_path / "retained-project"
    root.mkdir()
    source, _ = await create_session(client, root)
    await finish_copy(app)
    retained = source.json()
    removed = await seed(client, "removed-catalog-session")
    artifact = (await upload(client, session_id=removed["id"])).json()
    database = app.state.connections.business
    async with database.transaction() as transaction:
        existing_anchors = await transaction.connection.scalar(
            select(func.count()).select_from(fork_anchors)
        )
        snapshot = dict(
            (await transaction.connection.execute(select(file_snapshots))).mappings().one()
        )
        await transaction.connection.execute(
            insert(file_snapshots),
            [{**snapshot, "id": f"private-snapshot-{index}"} for index in range(100)],
        )
        await transaction.connection.execute(
            insert(artifacts),
            [
                {
                    "id": f"private-artifact-{index}",
                    "snapshot_json": {
                        **artifact,
                        "id": f"private-artifact-{index}",
                        "origin": {
                            "session_id": removed["id"],
                            "snapshot_id": f"private-snapshot-{index}",
                        },
                    },
                }
                for index in range(100)
            ],
        )
        await transaction.connection.execute(
            insert(fork_anchors),
            [
                {
                    "id": f"retained-anchor-{index}",
                    "source_session_id": retained["id"],
                    "message_ordinal": index,
                    "snapshot_id": snapshot["id"],
                    "exact": True,
                    "created_at": snapshot["created_at"],
                }
                for index in range(anchor_count)
            ],
        )
        await transaction.connection.execute(
            insert(retention_pins),
            [
                {
                    "owner_kind": "snapshot",
                    "owner_id": snapshot["id"],
                    "target_kind": "artifact",
                    "target_id": f"retained-target-{index}",
                    "reason": "Preserve an unrelated snapshot reference",
                }
                for index in range(pin_count)
            ],
        )
        # Existing current-format databases predate these optional performance indexes.
        for name in (
            "ix_zeek_fork_anchors_snapshot_id",
            "ix_zeek_copy_snapshot_cursors_snapshot_id",
            "ix_zeek_compression_previews_artifact_id",
        ):
            await transaction.connection.exec_driver_sql(f'DROP INDEX IF EXISTS "{name}"')
    await initialize_schema(database.engine)
    await remove(client, removed["id"])
    await database.engine.dispose()
    exclusive_work = 0

    def budget():
        nonlocal exclusive_work
        if database.maintenance.writer:
            exclusive_work += 1000
        return int(exclusive_work > 1_000_000)

    def configure(connection, _):
        connection.run_async(lambda native: native.set_progress_handler(budget, 1000))

    event.listen(database.engine.sync_engine, "connect", configure)
    try:
        result = await finish_delete(app)
        assert result.result.deleted_artifacts == 101
        assert result.result.deleted_snapshots == 100
    finally:
        event.remove(database.engine.sync_engine, "connect", configure)
        await database.engine.dispose()
    async with database.engine.connect() as connection:
        assert (
            await connection.scalar(select(func.count()).select_from(fork_anchors))
            == existing_anchors + anchor_count
        )
        assert (
            await connection.scalar(
                select(func.count())
                .select_from(retention_pins)
                .where(retention_pins.c.target_id.startswith("retained-target-"))
            )
            == pin_count
        )
        assert (await connection.execute(text("PRAGMA foreign_key_check"))).all() == []
        assert await connection.scalar(select(file_snapshots.c.id)) == snapshot["id"]
    assert (await client.get(f"/api/v1/sessions/{retained['id']}")).status_code == 200
