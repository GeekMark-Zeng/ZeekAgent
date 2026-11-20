"""File observation rechecks registered scope before publishing notifications."""

import asyncio
import threading
from contextlib import aclosing

import pytest
from sqlalchemy import event, update

from tests.api.test_change_views import app as app
from tests.api.test_change_views import client as client
from tests.api.test_change_views import register
from tests.api.test_resource_lifecycle import finish_delete, remove, seed
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.capabilities.files.internal.integrations.workspace_file_watch import (
    WorkspaceFileWatch,
)
from zeekagent.modules.service.internal.api import workspace_file_events
from zeekagent.modules.service.internal.api.event_stream import BoundedEventSourceResponse
from zeekagent.modules.service.internal.api.workspace_file_events import file_events
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces


async def test_disconnect_during_directory_recheck_returns_a_reusable_connection(
    app, client, tmp_path, monkeypatch
):
    root = tmp_path / "disconnect"
    root.mkdir()
    workspace_id = await register(client, root)
    db = app.state.connections.business
    started, disconnect, delivered = asyncio.Event(), asyncio.Event(), asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    invalidated = []
    require_workspace = workspace_file_events.require_workspace

    def hold_read():
        loop.call_soon_threadsafe(started.set)
        return int(release.wait(5))

    async def check_directory(connection, identifier):
        raw = await connection.get_raw_connection()
        await raw.driver_connection.create_function("hold_watch_read", 0, hold_read)
        await connection.exec_driver_sql("SELECT hold_watch_read()")
        return await require_workspace(connection, identifier)

    async def receive():
        await disconnect.wait()
        delivered.set()
        return {"type": "http.disconnect"}

    async def send(message):
        pass

    def on_invalidate(connection, record, error):
        invalidated.append(error)

    monkeypatch.setattr(workspace_file_events, "require_workspace", check_directory)
    event.listen(db.engine.sync_engine, "invalidate", on_invalidate)
    response = BoundedEventSourceResponse(file_events(db, workspace_id, WorkspaceFileWatch(root)))
    observer = asyncio.create_task(
        response({"type": "http", "asgi": {"spec_version": "2.3"}}, receive, send)
    )
    try:
        await asyncio.wait_for(started.wait(), 5)
        disconnect.set()
        await asyncio.wait_for(delivered.wait(), 5)
    finally:
        release.set()
        disconnect.set()
        await asyncio.wait_for(observer, 5)
        event.remove(db.engine.sync_engine, "invalidate", on_invalidate)
    assert invalidated == []
    assert db.engine.pool.checkedout() == 0


async def test_open_file_observer_does_not_block_cleanup_or_workspace_deletion(
    app, client, tmp_path
):
    root = tmp_path / "observed"
    root.mkdir()
    (root / "keep.txt").write_text("Original project", encoding="utf-8")
    identifier = await register(client, root)
    session = await seed(client)
    incoming = asyncio.Queue()
    await incoming.put({"type": "http.request", "body": b"", "more_body": False})
    ready = asyncio.Event()

    async def send(message):
        if message["type"] == "http.response.body" and b"workspace.watch_ready" in message["body"]:
            ready.set()

    observer = asyncio.create_task(
        app(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": f"/api/v1/workspaces/{identifier}/file-events",
                "query_string": b"",
                "headers": [(b"host", b"127.0.0.1:8765")],
                "client": ("127.0.0.1", 1234),
                "server": ("127.0.0.1", 8765),
            },
            incoming.get,
            send,
        )
    )
    try:
        await asyncio.wait_for(ready.wait(), 5)
        await remove(client, session["id"])
        completed = await asyncio.wait_for(finish_delete(app), 2)
        assert completed.status == "succeeded"
        deleted = await asyncio.wait_for(
            client.delete(
                f"/api/v1/workspaces/{identifier}",
                headers={"If-Match": '"1"', "Idempotency-Key": "delete-observed"},
            ),
            2,
        )
        assert deleted.status_code == 204, deleted.text
        assert (root / "keep.txt").read_text(encoding="utf-8") == "Original project"
    finally:
        await incoming.put({"type": "http.disconnect"})
        await asyncio.wait_for(observer, 5)


async def test_file_notifications_stop_when_the_workspace_registration_is_removed(
    app, client, tmp_path
):
    root = tmp_path / "workspace"
    root.mkdir()
    identifier = await register(client, root)
    database = app.state.connections.business
    async with aclosing(file_events(database, identifier, WorkspaceFileWatch(root))) as stream:
        async with asyncio.timeout(5):
            initial = await anext(stream)
            assert b"workspace.watch_ready" in initial
            assert str(root).encode() not in initial
            async with database.transaction() as transaction:
                await transaction.connection.execute(
                    update(workspaces)
                    .where(workspaces.c.id == identifier)
                    .values(deleted_at=utc_now().isoformat())
                )
            await asyncio.to_thread((root / "new.txt").write_text, "after revocation")
            with pytest.raises(ServiceError) as stopped:
                await anext(stream)
            assert stopped.value.status_code == 404
