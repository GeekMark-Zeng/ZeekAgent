"""HTTP subscriptions honor scope, replay windows, and native reconnect precedence."""

import asyncio
import gc
import json
import warnings
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

import pytest
from fastapi import FastAPI
from sqlalchemy.exc import SAWarning

from tests.api.contracts import assert_design_schema
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_snapshots import (
    RunSnapshotService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.event_log import EventScope
from zeekagent.config import AppSettings, EventSettings
from zeekagent.domain.resources import ContentBlock, SessionCreate, UserInput
from zeekagent.domain.runs import TurnCreate
from zeekagent.domain.serialization import utc_now
from zeekagent.service.bootstrap import create_app


@pytest.fixture
async def app(tmp_path: Path) -> AsyncIterator[FastAPI]:
    app = create_app(
        AppSettings(data_dir=tmp_path, events=EventSettings(heartbeat_seconds=0.01)),
        start_executor=False,
    )
    with warnings.catch_warnings(record=True) as observed:
        warnings.simplefilter("always", SAWarning)
        async with app.router.lifespan_context(app):
            yield app
        gc.collect()
        assert not [
            warning for warning in observed if "non-checked-in connection" in str(warning.message)
        ]


async def seed_run(app):
    session = await ResourceService(app.state.connections.business).create_session(
        SessionCreate(
            workspace_id=None,
            execution_mode="trusted_local",
        ),
        "session",
    )
    accepted = await app.state.runs.create_turn(
        session.body["id"],
        TurnCreate(
            input=UserInput.model_validate(
                {"content_blocks": [{"type": "text", "text": "Explain this."}]}
            )
        ),
        "turn",
    )
    return await app.state.runs.get(accepted.body["run_id"])


async def request(app, *, path="/api/v1/events", query=None, headers=(), frames=1):
    incoming = asyncio.Queue()
    await incoming.put({"type": "http.request", "body": b"", "more_body": False})
    starts, chunks = [], []

    async def send(message):
        if message["type"] == "http.response.start":
            starts.append(message)
        if message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))
            if len(chunks) >= frames:
                await incoming.put({"type": "http.disconnect"})

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": urlencode(query or {}).encode(),
        "root_path": "",
        "headers": [(b"host", b"127.0.0.1:8765"), *headers],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8765),
    }
    async with asyncio.timeout(5):
        await app(scope, incoming.get, send)
    assert len(starts) == 1
    return starts[0], b"".join(chunks)


@pytest.mark.parametrize("kind", ["run", "session", "service"])
async def test_first_subscription_replays_only_for_run_scope(app, kind):
    run = await seed_run(app)
    query = (
        {"run_id": run.id}
        if kind == "run"
        else {"session_id": run.session_id}
        if kind == "session"
        else {}
    )
    start, body = await request(app, query=query)
    assert start["status"] == 200
    assert b"text/event-stream" in dict(start["headers"])[b"content-type"]
    if kind == "run":
        assert b"event: run.created" in body
        assert run.id.encode() in body
    else:
        assert body == b": keep-alive\n\n"


async def test_reconnect_header_overrides_the_original_url_cursor(app):
    run = await seed_run(app)
    scope = EventScope(run_id=run.id)
    old = await app.state.events.start(scope, cursor=None, initial="replay")
    recent = await app.state.events.start(scope, cursor=None, initial="tail")
    await app.state.runs.claim("worker")
    start, body = await request(
        app, query={"run_id": run.id, "after": old}, headers=[(b"last-event-id", recent.encode())]
    )
    assert start["status"] == 200
    assert b"event: run.status" in body
    assert b"event: run.created" not in body


async def test_invalid_selected_header_does_not_fall_back_to_valid_after(app):
    run = await seed_run(app)
    cursor = await app.state.events.start(EventScope(run_id=run.id), cursor=None, initial="replay")
    start, body = await request(
        app, query={"run_id": run.id, "after": cursor}, headers=[(b"last-event-id", b"invalid")]
    )
    assert start["status"] == 400
    assert b"application/json" in dict(start["headers"])[b"content-type"]
    assert json.loads(body)["error"]["code"] == "invalid_request"


async def test_empty_header_uses_the_after_cursor(app):
    run = await seed_run(app)
    cursor = await app.state.events.start(EventScope(run_id=run.id), cursor=None, initial="replay")
    start, body = await request(
        app, query={"run_id": run.id, "after": cursor}, headers=[(b"last-event-id", b"")]
    )
    assert start["status"] == 200
    assert b"event: run.created" in body


async def test_expired_cursor_returns_json_before_streaming_headers(app):
    run = await seed_run(app)
    cursor = await app.state.events.start(EventScope(run_id=run.id), cursor=None, initial="replay")
    await app.state.events.prune(utc_now() + timedelta(seconds=1))
    start, body = await request(app, query={"run_id": run.id, "after": cursor})
    assert start["status"] == 410
    error = json.loads(body)
    assert_design_schema("ErrorResponse", error)
    assert error["error"]["details"]["snapshot_url"] == f"/api/v1/runs/{run.id}/snapshot"
    assert b"text/event-stream" not in dict(start["headers"])[b"content-type"]
    restored, snapshot_body = await request(app, path=error["error"]["details"]["snapshot_url"])
    assert restored["status"] == 200
    assert_design_schema("RunSnapshot", json.loads(snapshot_body))


async def test_event_scope_cannot_be_changed_when_reconnecting(app):
    run = await seed_run(app)
    cursor = await app.state.events.start(EventScope(run_id=run.id), cursor=None, initial="replay")
    start, body = await request(app, query={"session_id": run.session_id, "after": cursor})
    assert start["status"] == 400
    assert json.loads(body)["error"]["code"] == "invalid_request"


@pytest.mark.parametrize(
    "query,headers,status",
    [
        ({"run_id": "missing"}, [], 404),
        ({"session_id": "missing"}, [], 404),
        ({"run_id": "one", "session_id": "two"}, [], 400),
        ({}, [(b"last-event-id", b"one"), (b"last-event-id", b"two")], 400),
    ],
)
async def test_invalid_event_requests_do_not_open_a_stream(app, query, headers, status):
    start, body = await request(app, query=query, headers=headers)
    assert start["status"] == status
    assert "error" in json.loads(body)


async def test_run_and_turn_run_list_are_readable_over_http(app):
    run = await seed_run(app)
    start, body = await request(app, path=f"/api/v1/runs/{run.id}")
    assert start["status"] == 200
    assert dict(start["headers"])[b"etag"] == b'"1"'
    assert_design_schema("Run", json.loads(body))
    start, body = await request(app, path=f"/api/v1/turns/{run.turn_id}/runs")
    assert start["status"] == 200
    page = json.loads(body)
    assert_design_schema("RunPage", page)
    assert [item["id"] for item in page["items"]] == [run.id]


async def test_repeated_stream_disconnects_return_database_connections(app):
    run = await seed_run(app)
    with warnings.catch_warnings(record=True) as observed:
        warnings.simplefilter("always", SAWarning)
        for _ in range(12):
            start, _ = await request(app, query={"run_id": run.id})
            assert start["status"] == 200
            gc.collect()
        assert not [
            warning for warning in observed if "non-checked-in connection" in str(warning.message)
        ]


async def test_run_snapshot_cursor_and_history_pages_share_a_fixed_read_view(app):
    run = await seed_run(app)
    database = app.state.connections.business
    history = HistoryService(database)
    async with database.transaction() as transaction:
        earlier = await history.record_message(
            transaction,
            run.session_id,
            "assistant",
            [ContentBlock(type="text", text="An earlier response.")],
            turn_id=run.turn_id,
        )
    snapshot = await RunSnapshotService(database, page_size=1).capture(run.id)
    await app.state.runs.claim("worker")
    async with database.transaction() as transaction:
        await history.record_message(
            transaction,
            run.session_id,
            "user",
            [ContentBlock(type="text", text="A later input.")],
            turn_id=run.turn_id,
        )
    assert snapshot.run.status == "queued"
    assert len(snapshot.messages) == 1
    page_link = urlsplit(snapshot.page_links["messages"])
    start, body = await request(app, path=page_link.path, query=parse_qsl(page_link.query))
    page = json.loads(body)
    assert start["status"] == 200
    assert [item["id"] for item in page["items"]] == [earlier.id]
    assert page["next_cursor"] is None
    events = await app.state.events.read(EventScope(run_id=run.id), snapshot.snapshot_cursor)
    assert [event.type for event in events.events] == ["run.status"]
    assert snapshot.checkpoint_sync == "unverified"
