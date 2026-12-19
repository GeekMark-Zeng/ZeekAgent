"""Rendering one saved file must not enumerate unrelated artifact history."""

import pytest
from sqlalchemy import event, insert

from tests.api.test_change_views import app as app
from tests.api.test_change_views import client as client
from tests.api.test_checkpoint_details import history as history
from zeekagent.adapters.storage.api.artifact_tables import artifacts


@pytest.mark.parametrize("source", ["checkpoint", "task"])
async def test_opening_one_diff_has_bounded_database_work_with_unrelated_snapshots(
    app, client, history, source
):
    session, run, first, _, _ = history
    if source == "task":
        from tests.api.test_change_views import record_effect, saved_file

        saved = await saved_file(client, session, b"task file\n", "one-file")
        await record_effect(app, session, run, "one-write", None, saved)
    database = app.state.connections.business
    async with database.transaction() as tx:
        await tx.connection.execute(
            insert(artifacts),
            [
                {
                    "id": f"noise-{i}",
                    "snapshot_json": {
                        "digest": "irrelevant",
                        "origin": {"snapshot_id": f"other-{i}", "session_id": "unrelated"},
                    },
                }
                for i in range(16000)
            ],
        )
    await database.engine.dispose()
    work = 0

    def count():
        nonlocal work
        work += 1000
        return 0

    def configure(connection, _):
        connection.run_async(lambda native: native.set_progress_handler(count, 1000))

    event.listen(database.engine.sync_engine, "connect", configure)
    try:
        params = (
            {"view": "diff", "path": "a.txt", "checkpoint_id": first}
            if source == "checkpoint"
            else {"view": "diff", "path": "game.js"}
        )
        response = await client.get(f"/api/v1/runs/{run}/change-diff", params=params)
        assert response.status_code == 200, response.text
        expected = "checkpoint one" if source == "checkpoint" else "task file"
        assert response.json()["page"]["rows"][0 if source == "task" else -1]["content"] == expected
        assert work < 12000, f"Opening this file took at least {work} SQLite VM instructions"
    finally:
        event.remove(database.engine.sync_engine, "connect", configure)
        await database.engine.dispose()
