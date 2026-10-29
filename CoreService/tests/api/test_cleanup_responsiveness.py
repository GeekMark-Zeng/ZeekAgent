"""Session reclamation stays observable and bounds work across streamed message versions."""

import asyncio

from sqlalchemy import event, func, insert, select, text, update

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_forks import record
from tests.api.test_resource_lifecycle import finish_delete, remove, seed
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
)
from zeekagent.modules.storage.internal.persistence.search import search_tokens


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
