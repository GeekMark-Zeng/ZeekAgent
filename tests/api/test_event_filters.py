"""Filtered subscriptions preserve cursor identity and complete run streams."""

from tests.api.test_events import app as app
from tests.api.test_events import request, seed_run
from zeekagent.adapters.storage.api.event_log import EventScope
from zeekagent.domain.events import EventDraft


async def test_filtered_stream_omits_delta_payloads_before_http_and_keeps_control_events(app):
    run = await seed_run(app)
    log = app.state.events
    filtered = EventScope(run_id=run.id, exclude_deltas=True)
    cursor = await log.start(filtered, cursor=None, initial="tail")
    async with app.state.connections.business.transaction() as tx:
        for kind in ("message.delta", "reasoning.delta", "run.status"):
            await tx.append_event(
                EventDraft(
                    type=kind,
                    run_id=run.id,
                    session_id=run.session_id,
                    payload={"text": "private-stream-content"}
                    if kind.endswith(".delta")
                    else {"status": "running"},
                )
            )
    start, body = await request(
        app, query={"run_id": run.id, "exclude_deltas": True, "after": cursor}
    )
    assert start["status"] == 200
    assert b"event: run.status" in body
    assert b".delta" not in body and b"private-stream-content" not in body
    full = EventScope(run_id=run.id)
    batch = await log.read(full, await log.start(full, cursor=None, initial="replay"))
    assert {"message.delta", "reasoning.delta"} <= {event.type for event in batch.events}


async def test_filtered_cursor_cannot_resume_an_unfiltered_stream(app):
    run = await seed_run(app)
    scope = EventScope(run_id=run.id, exclude_deltas=True)
    cursor = await app.state.events.start(scope, cursor=None, initial="tail")
    start, _ = await request(app, query={"run_id": run.id, "after": cursor})
    assert start["status"] == 400


async def test_delta_only_batches_advance_without_replaying_or_losing_later_events(app):
    run = await seed_run(app)
    log = app.state.events
    scope = EventScope(run_id=run.id, exclude_deltas=True)
    cursor = await log.start(scope, cursor=None, initial="tail")
    async with app.state.connections.business.transaction() as tx:
        for _ in range(200):
            await tx.append_event(
                EventDraft(type="message.delta", run_id=run.id, payload={"text": "fragment"})
            )
    batch = await log.read(scope, cursor)
    assert not batch.events and batch.cursor != cursor
    async with app.state.connections.business.transaction() as tx:
        last = await tx.append_event(
            EventDraft(type="run.status", run_id=run.id, payload={"status": "running"})
        )
    assert (await log.read(scope, batch.cursor)).events == (last,)
