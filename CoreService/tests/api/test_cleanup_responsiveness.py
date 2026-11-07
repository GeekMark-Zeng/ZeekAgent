"""Session reclamation stays observable and bounds work across streamed message versions."""

import asyncio
import threading
import time

from sqlalchemy import event, func, insert, select, text, update

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_artifacts import upload
from tests.api.test_change_views import register
from tests.api.test_forks import record
from tests.api.test_resource_lifecycle import finish_delete, remove, seed
from tests.api.test_working_copies import create_session, finish_copy
from zeekagent.modules.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
)
from zeekagent.modules.storage.internal.persistence.search import search_tokens


async def test_waiting_cleanup_does_not_hold_up_unrelated_workspace_deletion(app, client, tmp_path):
    identifier = await register(client, tmp_path)
    session = await seed(client)
    await remove(client, session["id"])
    cleanup = None
    try:
        async with app.state.connections.business.maintenance.use():
            cleanup = asyncio.create_task(finish_delete(app))
            await asyncio.sleep(0.05)
            assert not cleanup.done()
            response = await asyncio.wait_for(
                client.delete(
                    f"/api/v1/workspaces/{identifier}",
                    headers={"If-Match": '"1"', "Idempotency-Key": "unrelated-delete"},
                ),
                1,
            )
            assert response.status_code == 204, response.text
    finally:
        if cleanup is not None:
            assert (await asyncio.wait_for(cleanup, 5)).status == "succeeded"


async def test_slow_manifest_scan_allows_writes_and_rechecks_new_shared_blob_references(
    app, client, tmp_path, monkeypatch
):
    root = tmp_path / "survivor"
    root.mkdir()
    (root / "keep.txt").write_text("Keep the project", encoding="utf-8")
    survivor, _ = await create_session(client, root)
    await finish_copy(app)
    removed = await seed(client, "removed")
    original = (
        await upload(
            client,
            data=b"Shared bytes",
            media="text/plain",
            key="original",
            session_id=removed["id"],
        )
    ).json()
    await remove(client, removed["id"])
    started = threading.Event()
    release = threading.Event()
    started_at = []
    read = SnapshotContentStore.read_manifest

    def slow_read(store, reference):
        if not started.is_set():
            started_at.append(time.monotonic())
            started.set()
            release.wait(3)
        return read(store, reference)

    monkeypatch.setattr(SnapshotContentStore, "read_manifest", slow_read)
    cleanup = asyncio.create_task(finish_delete(app))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        shared = await asyncio.wait_for(
            upload(
                client,
                data=b"Shared bytes",
                media="text/plain",
                key="shared",
                session_id=survivor.json()["id"],
            ),
            1,
        )
        assert time.monotonic() - started_at[0] < 1
        assert shared.status_code == 201, shared.text
        release.set()
        result = await asyncio.wait_for(cleanup, 5)
        assert result.status == "succeeded" and result.result.deleted_blobs == 0
        assert (await client.get(original["content_url"])).status_code == 404
        assert (await client.get(shared.json()["content_url"])).content == b"Shared bytes"
        assert (root / "keep.txt").read_text(encoding="utf-8") == "Keep the project"
    finally:
        release.set()
        await asyncio.gather(cleanup, return_exceptions=True)


async def test_cleanup_status_and_health_remain_readable_during_reclamation(app, client):
    session = await seed(client)
    accepted = await remove(client, session["id"])
    lease = await app.state.jobs.claim_next({"session_delete"})
    assert lease is not None
    protected = None
    async with app.state.connections.business.maintenance.reclaim():
        protected = asyncio.create_task(client.get(f"/api/v1/sessions/{session['id']}"))
        health, ready, job = await asyncio.wait_for(
            asyncio.gather(
                client.get("/api/v1/health"),
                client.get("/readyz"),
                client.get(f"/api/v1/jobs/{accepted.json()['job_id']}"),
            ),
            timeout=1,
        )
        assert health.status_code == 200
        assert ready.status_code == 200 and ready.json() == {"status": "ready"}
        assert job.status_code == 200 and job.json()["status"] == "running"
        assert not protected.done()
    assert (await protected).status_code == 404


async def test_cleanup_many_message_versions_finishes_with_bounded_database_work(app, client):
    removed = await seed(client, "removed")
    retained = await seed(client, "retained")
    private = await record(app, removed["id"], text="private history")
    shared = await record(app, retained["id"], text="retained history")
    database = app.state.connections.business
    async with database.transaction() as transaction:
        for message, count in ((private, 180), (shared, 1000)):
            await transaction.connection.execute(
                insert(message_versions),
                [
                    {
                        "message_id": message.id,
                        "version": version,
                        "snapshot_json": message.model_copy(update={"version": version}).model_dump(
                            mode="json"
                        ),
                    }
                    for version in range(2, count + 1)
                ],
            )
            await transaction.connection.execute(
                text(
                    "INSERT INTO zeek_message_search (rowid, tokens) "
                    "SELECT search_id, :tokens FROM zeek_message_versions "
                    "WHERE message_id = :id AND version = :version"
                ),
                [
                    {
                        "id": message.id,
                        "version": version,
                        "tokens": " ".join(search_tokens(message.content_blocks[0].text)),
                    }
                    for version in range(2, count + 1)
                ],
            )
            await transaction.connection.execute(
                update(messages).where(messages.c.id == message.id).values(version=count)
            )
    await remove(client, removed["id"])
    work = 0

    def budget():
        nonlocal work
        work += 1000
        return int(work > 500_000)

    def limit_connection(connection, _):
        connection.run_async(lambda native: native.set_progress_handler(budget, 1000))

    event.listen(database.engine.sync_engine, "connect", limit_connection)
    try:
        completed = await finish_delete(app)
        assert completed.status == "succeeded"
        assert completed.result.deleted_messages == 1
    finally:
        event.remove(database.engine.sync_engine, "connect", limit_connection)
    async with database.engine.connect() as connection:
        assert (
            await connection.scalar(select(messages.c.id).where(messages.c.id == private.id))
            is None
        )
        assert (
            await connection.scalar(
                select(func.count())
                .select_from(message_versions)
                .where(message_versions.c.message_id == shared.id)
            )
            == 1000
        )
        assert await connection.scalar(text("SELECT count(*) FROM zeek_message_search")) == 1000
        assert (await connection.execute(text("PRAGMA foreign_key_check"))).all() == []
