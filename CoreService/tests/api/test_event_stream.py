"""SSE backpressure and disconnects release producers without blocking writes."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from starlette.requests import ClientDisconnect

from tests.api.contracts import assert_design_schema
from zeekagent.config import AppSettings
from zeekagent.domain.events import EventDraft
from zeekagent.modules.service.internal.api.event_stream import (
    BoundedEventSourceResponse,
    event_bytes,
)
from zeekagent.modules.storage.internal.persistence.connections import Connections
from zeekagent.modules.storage.internal.persistence.event_log import EventLog, EventScope


async def test_native_wire_frames_include_public_envelope_and_reconnect_cursor(tmp_path: Path):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    assert connections.business is not None
    log = EventLog(connections.business)
    scope = EventScope(run_id="run-1")
    cursor = await log.start(scope, cursor=None, initial="replay")
    async with connections.business.transaction() as transaction:
        event = await transaction.append_event(
            EventDraft(
                type="run.status",
                session_id="session-1",
                turn_id="turn-1",
                run_id="run-1",
                generation=1,
                payload={"status": "running", "version": 2, "reason": None},
            )
        )
    body = event_bytes(log, scope, cursor, heartbeat_seconds=0.01)
    try:
        frame = (await anext(body)).decode("utf-8")
        fields = dict(line.split(": ", 1) for line in frame.strip().splitlines())
        assert fields["event"] == "run.status"
        assert fields["id"] != event.event_id
        envelope = json.loads(fields["data"])
        assert envelope == event.model_dump(mode="json")
        assert_design_schema("ServerEvent", envelope)
        assert not (await log.read(scope, fields["id"])).events
        assert await anext(body) == b": keep-alive\n\n"
    finally:
        await body.aclose()
        await connections.close()


async def test_global_replay_bounds_each_send_and_can_resume_inside_a_coalesced_chunk(
    tmp_path: Path,
):
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    assert connections.business is not None
    database = connections.business
    log = EventLog(database)
    scope = EventScope(exclude_deltas=True)
    cursor = await log.start(scope, cursor=None, initial="tail")
    try:
        async with database.transaction() as transaction:
            for index in range(20):
                await transaction.append_event(
                    EventDraft(
                        type="hyper.task.changed",
                        payload={"index": index, "label": "L" * (65536 if index == 18 else 1)},
                    )
                )
        body = event_bytes(log, scope, cursor, heartbeat_seconds=10)
        try:
            async with asyncio.timeout(2):
                chunks = [await anext(body) for _ in range(4)]
        finally:
            await body.aclose()
        assert [chunk.count(b"\n\n") for chunk in chunks] == [16, 2, 1, 1]
        assert [len(chunk) > 65536 for chunk in chunks] == [False, False, True, False]
        frames = [
            dict(line.split(": ", 1) for line in frame.decode("utf-8").splitlines())
            for frame in b"".join(chunks).split(b"\n\n")
            if frame
        ]
        assert [json.loads(frame["data"])["payload"]["index"] for frame in frames] == list(
            range(20)
        )
        remaining = await log.read(scope, frames[6]["id"])
        assert [event.payload["index"] for event in remaining.events] == list(range(7, 20))
    finally:
        await connections.close()


async def test_slow_network_send_times_out_and_closes_the_producer():
    closed = asyncio.Event()

    async def content() -> AsyncIterator[bytes]:
        try:
            yield b": keep-alive\n\n"
        finally:
            closed.set()

    sent = []

    async def send(message):
        if message["type"] == "http.response.body":
            await asyncio.Event().wait()
        sent.append(message)

    async def receive():
        await asyncio.Event().wait()

    response = BoundedEventSourceResponse(content(), send_timeout_seconds=0.01)
    with pytest.raises(ClientDisconnect):
        await response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)
    assert closed.is_set()
    assert len(sent) == 1
    assert sent[0]["status"] == 200
    assert b"text/event-stream" in dict(sent[0]["headers"])[b"content-type"]


async def test_client_disconnect_closes_the_stream_producer():
    closed = asyncio.Event()
    frame_sent = asyncio.Event()

    async def content() -> AsyncIterator[bytes]:
        try:
            yield b": keep-alive\n\n"
            await asyncio.Event().wait()
        finally:
            closed.set()

    async def send(message):
        if message["type"] == "http.response.body":
            frame_sent.set()

    async def receive():
        await frame_sent.wait()
        return {"type": "http.disconnect"}

    response = BoundedEventSourceResponse(content())
    await response({"type": "http", "asgi": {"spec_version": "2.3"}}, receive, send)
    assert closed.is_set()
