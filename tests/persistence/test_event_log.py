"""Event replay remains ordered, bounded, and recoverable across reconnects."""

import asyncio
from collections import Counter
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence import tables as tables
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog, EventScope
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import utc_now


@pytest.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    assert connections.business is not None
    try:
        yield connections.business
    finally:
        await connections.close()


async def append(database: Database, *, session: str = "session-1", run: str = "run-1"):
    async with database.transaction() as transaction:
        return await transaction.append_event(
            EventDraft(
                type="run.status",
                session_id=session,
                run_id=run,
                payload={"status": "running", "version": 2, "reason": None},
            )
        )


async def test_replay_is_scope_bound_bounded_and_resumes_after_the_last_event(database):
    log = EventLog(database, batch_size=2)
    expected = [await append(database)]
    await append(database, session="session-2", run="run-2")
    expected.extend([await append(database), await append(database)])
    scope = EventScope(run_id="run-1")
    cursor = await log.start(scope, cursor=None, initial="replay")
    first = await log.read(scope, cursor)
    assert first.events == tuple(expected[:2])
    second = await log.read(scope, first.cursor)
    assert second.events == tuple(expected[2:])
    assert not (await log.read(scope, second.cursor)).events
    with pytest.raises(ServiceError) as error:
        await log.read(EventScope(session_id="session-1"), first.cursor)
    assert error.value.code == ErrorCode.INVALID_REQUEST


async def test_tail_subscription_omits_old_events_and_sees_new_commits(database):
    log = EventLog(database)
    await append(database)
    cursor = await log.start(EventScope(), cursor=None, initial="tail")
    expected = await append(database)
    assert (await log.read(EventScope(), cursor)).events == (expected,)


async def test_rolled_back_event_is_not_visible_to_replay(database):
    log = EventLog(database)
    cursor = await log.start(EventScope(), cursor=None, initial="replay")
    with pytest.raises(RuntimeError):
        async with database.transaction() as transaction:
            await transaction.append_event(EventDraft(type="run.status", payload={}))
            raise RuntimeError("Roll back this event.")
    assert not (await log.read(EventScope(), cursor)).events


@pytest.mark.parametrize("cursor", ["", "invalid", "a.b.c", "x" * 2049, "e30.e30"])
async def test_malformed_cursor_is_rejected_before_subscription(database, cursor):
    with pytest.raises(ServiceError) as error:
        await EventLog(database).start(EventScope(), cursor=cursor, initial="tail")
    assert error.value.code == ErrorCode.INVALID_REQUEST


async def test_cursor_signature_tampering_is_rejected(database):
    log = EventLog(database)
    cursor = await log.start(EventScope(), cursor=None, initial="tail")
    payload, signature = cursor.split(".")
    signature = ("A" if signature[0] != "A" else "B") + signature[1:]
    with pytest.raises(ServiceError) as error:
        await log.read(EventScope(), payload + "." + signature)
    assert error.value.code == ErrorCode.INVALID_REQUEST


async def test_pruning_all_events_preserves_the_head_and_expires_older_cursors(database):
    log = EventLog(database)
    scope = EventScope(run_id="run-1")
    old = await log.start(scope, cursor=None, initial="replay")
    first = await append(database)
    latest = await log.start(scope, cursor=None, initial="tail")
    assert await log.prune(utc_now() + timedelta(seconds=1)) == 1
    with pytest.raises(ServiceError) as error:
        await log.read(scope, old)
    assert error.value.code == ErrorCode.EVENT_CURSOR_EXPIRED
    assert error.value.details["snapshot_url"] == "/api/v1/runs/run-1/snapshot"
    assert not (await log.read(scope, latest)).events
    second = await append(database)
    assert second.sequence > first.sequence
    assert (await log.read(scope, latest)).events == (second,)


async def test_changed_epoch_requires_resynchronization(database):
    log = EventLog(database)
    cursor = await log.start(EventScope(), cursor=None, initial="tail")
    async with database.transaction() as transaction:
        await transaction.connection.execute(
            update(tables.service_meta)
            .where(tables.service_meta.c.key == "event_epoch")
            .values(value_json="epoch-rebuilt")
        )
    with pytest.raises(ServiceError) as error:
        await log.start(EventScope(), cursor=cursor, initial="tail")
    assert error.value.status_code == 410


async def test_cursor_survives_service_restart(tmp_path: Path):
    first = Connections(AppSettings(data_dir=tmp_path))
    await first.open()
    assert first.business is not None
    cursor = await EventLog(first.business).start(EventScope(), cursor=None, initial="replay")
    expected = await append(first.business)
    await first.close()
    second = Connections(AppSettings(data_dir=tmp_path))
    await second.open()
    assert second.business is not None
    try:
        assert (await EventLog(second.business).read(EventScope(), cursor)).events == (expected,)
    finally:
        await second.close()


async def test_idle_follow_emits_a_comment_marker_without_consuming_sequence(database):
    log = EventLog(database)
    cursor = await log.start(EventScope(), cursor=None, initial="tail")
    stream = log.follow(EventScope(), cursor, heartbeat_seconds=0.01)
    try:
        assert await anext(stream) is None
        expected = await append(database)
        event, event_cursor = await anext(stream)
        assert event == expected
        assert not (await log.read(EventScope(), event_cursor)).events
    finally:
        await stream.aclose()


async def test_follow_only_rereads_scopes_touched_by_committed_events(database):
    """An unrelated token must not send every open session back to SQLite."""
    run = EventScope(run_id="first")
    session = EventScope(session_id="shared")
    other_run = EventScope(run_id="second")
    filtered = EventScope(exclude_deltas=True)
    other_session = EventScope(session_id="elsewhere")
    scopes = [run, session, other_run, filtered, other_session]
    initial = {scope: asyncio.Event() for scope in scopes}
    reads: Counter[EventScope] = Counter()

    class MeasuredLog(EventLog):
        async def read(self, scope, cursor):
            reads[scope] += 1
            result = await super().read(scope, cursor)
            initial[scope].set()
            return result

    log = MeasuredLog(database)
    streams = {
        scope: log.follow(scope, await log.start(scope, cursor=None, initial="tail"))
        for scope in scopes
    }
    active = {scope: asyncio.create_task(anext(stream)) for scope, stream in streams.items()}
    try:
        async with asyncio.timeout(5):
            await asyncio.gather(*(ready.wait() for ready in initial.values()))
            async with database.transaction() as tx:
                event = await tx.append_event(
                    EventDraft(
                        type="message.delta", run_id="first", session_id="shared", payload={}
                    )
                )
            assert (await active[run])[0] == event
            assert (await active[session])[0] == event
            assert reads == Counter(
                {run: 2, session: 2, other_run: 1, filtered: 1, other_session: 1}
            )
            async with database.transaction() as tx:
                await tx.append_events(
                    [
                        EventDraft(type="reasoning.delta", run_id="first", payload={}),
                        EventDraft(
                            type="run.finished", session_id="elsewhere", run_id="second", payload={}
                        ),
                    ]
                )
            received = [await active[scope] for scope in (other_run, other_session, filtered)]
            assert all(
                item[0].type == "run.finished" and item[0].run_id == "second" for item in received
            )
    finally:
        for waiter in active.values():
            waiter.cancel()
        await asyncio.gather(*active.values(), return_exceptions=True)
        for stream in streams.values():
            await stream.aclose()


async def test_follow_catches_a_commit_during_read_and_shares_no_cursor_with_a_peer(database):
    scope = EventScope(session_id="session-1", exclude_deltas=True)
    reading, release = asyncio.Event(), asyncio.Event()

    class DelayedLog(EventLog):
        async def read(self, scope, cursor):
            result = await super().read(scope, cursor)
            reading.set()
            await release.wait()
            return result

    cursor = await EventLog(database).start(scope, cursor=None, initial="tail")
    slow = DelayedLog(database).follow(scope, cursor)
    peer = EventLog(database).follow(scope, cursor)
    pending = asyncio.create_task(anext(slow))
    try:
        async with asyncio.timeout(5):
            await reading.wait()
            first = await append(database)
            assert (await anext(peer))[0] == first
            await peer.aclose()
            second = await append(database)
            release.set()
            assert (await pending)[0] == first
            assert (await anext(slow))[0] == second
    finally:
        release.set()
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
        await peer.aclose()
        await slow.aclose()


async def test_caller_cancellation_does_not_hide_a_durable_event(database, monkeypatch):
    log = EventLog(database)
    scope = EventScope(run_id="run-1")
    cursor = await log.start(scope, cursor=None, initial="tail")
    changed = database.event_signals.next_commit(scope)
    persisted, release = asyncio.Event(), asyncio.Event()
    commit = AsyncConnection.commit

    async def delay_acknowledgement(connection):
        await commit(connection)
        persisted.set()
        await release.wait()

    monkeypatch.setattr(AsyncConnection, "commit", delay_acknowledgement)
    writer = asyncio.create_task(append(database))
    try:
        await asyncio.wait_for(persisted.wait(), 2)
        writer.cancel()
        await asyncio.sleep(0)
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await writer

    batch = await log.read(scope, cursor)
    assert [event.type for event in batch.events] == ["run.status"]
    assert changed.is_set(), "The subscriber should not need to wait for its next heartbeat."
