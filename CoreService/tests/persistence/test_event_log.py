"""Event replay remains ordered, bounded, and recoverable across reconnects."""

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import update

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.storage.internal.persistence import tables as tables
from zeekagent.modules.storage.internal.persistence.connections import Connections
from zeekagent.modules.storage.internal.persistence.event_log import EventLog, EventScope
from zeekagent.modules.storage.internal.persistence.transactions import Database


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
