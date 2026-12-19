"""Bound list work for visible sessions and large immutable message histories."""

import asyncio

from sqlalchemy import event, func, insert, select

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_events import seed_run
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.pagination import Paginator
from zeekagent.adapters.storage.internal.persistence.tables import list_snapshot_items
from zeekagent.domain.resources import ContentBlock


async def test_session_inventory_checks_visibility_in_bulk(app, client):
    database = app.state.connections.business
    await seed_run(app)
    async with database.transaction() as tx:
        original = (await tx.connection.execute(select(sessions))).mappings().one()
        await tx.connection.execute(
            insert(sessions),
            [dict(original, id=f"session_{i:032d}", active_run_id=None) for i in range(100)],
        )
    calls = 0

    def count(*_):
        nonlocal calls
        calls += 1

    engine = database.engine.sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        response = await client.get("/api/v1/sessions", params={"limit": 50})
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert response.status_code == 200, response.text
    page = response.json()
    assert len(page["items"]) == 50 and page["next_cursor"]
    assert calls < 32, f"Reading one session page required {calls} SQL calls."


async def test_history_cursor_does_not_duplicate_every_completed_message_body(app, client):
    database = app.state.connections.business
    run = await seed_run(app)
    history = HistoryService(database)
    body = "Observed the confirmed item. " * 500
    async with database.transaction() as tx:
        for i in range(6):
            await history.record_message(
                tx,
                run.session_id,
                "assistant",
                [ContentBlock(type="text", text=f"{i} {body}")],
                turn_id=run.turn_id,
            )
    url = f"/api/v1/sessions/{run.session_id}/messages"
    params = {"role": "assistant", "limit": 2}
    page = (await client.get(url, params=params)).json()
    assert (await client.get(url, params={"cursor": page["next_cursor"]})).status_code == 400
    invalid = {**params, "cursor": page["next_cursor"] + "x"}
    assert (await client.get(url, params=invalid)).status_code == 410
    items = page["items"]
    while page["next_cursor"]:
        page = (await client.get(url, params={**params, "cursor": page["next_cursor"]})).json()
        items.extend(page["items"])
    assert [item["content_blocks"][0]["text"] for item in items] == [
        f"{i} {body}" for i in range(6)
    ]
    async with database.engine.connect() as conn:
        stored = await conn.scalar(
            select(func.sum(func.length(list_snapshot_items.c.payload_json))).where(
                list_snapshot_items.c.snapshot_id == page["snapshot_cursor"]
            )
        )
    assert stored < len(body), f"The cursor copied {stored} bytes of message history."


async def test_frozen_history_pages_can_advance_while_a_write_is_in_progress(app):
    database = app.state.connections.business
    run = await seed_run(app)
    history = HistoryService(database)
    async with database.transaction() as tx:
        for body in ("One", "Two"):
            await history.record_message(
                tx,
                run.session_id,
                "assistant",
                [ContentBlock(type="text", text=body)],
                turn_id=run.turn_id,
            )
    first = await history.list_messages(run.session_id, limit=1, cursor=None, snapshot_cursor=None)
    assert first.next_cursor
    ready = asyncio.Event()

    async def read_tail():
        await ready.wait()
        cursor = first.next_cursor
        for body in ("One", "Two"):
            assert cursor
            page = await history.list_messages(
                run.session_id, limit=1, cursor=cursor, snapshot_cursor=first.snapshot_cursor
            )
            assert [item["content_blocks"][0]["text"] for item in page.items] == [body]
            cursor = page.next_cursor
        assert cursor is None

    reader = asyncio.create_task(read_tail())
    async with database.transaction() as tx:
        await history.record_message(
            tx,
            run.session_id,
            "assistant",
            [ContentBlock(type="text", text="Three")],
            turn_id=run.turn_id,
        )
        # A reader of a committed snapshot must not queue behind this unrelated write.
        ready.set()
        await asyncio.wait_for(reader, 2)


async def test_legacy_full_payload_message_cursor_can_finish_via_current_history(app):
    database = app.state.connections.business
    run = await seed_run(app)
    history = HistoryService(database)
    async with database.transaction() as tx:
        messages = [
            await history.record_message(
                tx,
                run.session_id,
                "assistant",
                [ContentBlock(type="text", text=body)],
                turn_id=run.turn_id,
            )
            for body in ("One", "Two", "Three")
        ]

    async def legacy_reader(_transaction):
        return [message.model_dump(mode="json") for message in messages]

    first = await Paginator(database).page(
        {
            "resource": "messages",
            "session_id": run.session_id,
            "role": "assistant",
            "invocation_id": None,
        },
        legacy_reader,
        limit=1,
    )
    cursor = first.next_cursor
    for message in messages[1:]:
        assert cursor
        page = await history.list_messages(
            run.session_id,
            limit=100,
            cursor=cursor,
            snapshot_cursor=first.snapshot_cursor,
            role="assistant",
        )
        assert page.items == [message.model_dump(mode="json")]
        cursor = page.next_cursor
    assert cursor is None
