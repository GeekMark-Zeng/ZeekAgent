"""SSE wire encoding and bounded network sends using FastAPI's native encoder."""

import asyncio
from collections.abc import AsyncGenerator, Iterable, Iterator
from contextlib import aclosing

from fastapi.sse import EventSourceResponse, format_sse_event
from starlette.types import Message, Receive, Scope, Send

from zeekagent.adapters.storage.api.event_log import EventLog, EventScope
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import StoredEvent
from zeekagent.domain.serialization import canonical_json

_MAX_FRAMES = 16
_MAX_SEND_BYTES = 64 * 1024


def _wire_chunks(batch: Iterable[tuple[StoredEvent, str]], combine: bool) -> Iterator[bytes]:
    frames: list[bytes] = []
    size = 0
    for event, cursor in batch:
        frame = format_sse_event(
            data_str=canonical_json(event.model_dump(mode="json")),
            event=event.type,
            id=cursor,
        )
        if not combine:
            yield frame
            continue
        if frames and size + len(frame) > _MAX_SEND_BYTES:
            yield b"".join(frames)
            frames.clear()
            size = 0
        frames.append(frame)
        size += len(frame)
        if len(frames) == _MAX_FRAMES or size >= _MAX_SEND_BYTES:
            yield b"".join(frames)
            frames.clear()
            size = 0
    if frames:
        yield b"".join(frames)


async def event_bytes(
    log: EventLog, scope: EventScope, cursor: str, *, heartbeat_seconds: float
) -> AsyncGenerator[bytes, None]:
    combine = scope.exclude_deltas and scope.run_id is None and scope.session_id is None
    stream = log.follow_batches(scope, cursor, heartbeat_seconds=heartbeat_seconds)
    try:
        async with aclosing(stream):
            async for batch in stream:
                if batch is None:
                    yield format_sse_event(comment="keep-alive")
                else:
                    for chunk in _wire_chunks(batch, combine):
                        yield chunk
    except ServiceError as exc:
        if exc.code != ErrorCode.EVENT_CURSOR_EXPIRED:
            raise
        # Headers were already sent. Close; reconnect validation will return HTTP 410.


class BoundedEventSourceResponse(EventSourceResponse):
    def __init__(
        self, content: AsyncGenerator[bytes, None], *, send_timeout_seconds: float = 15
    ) -> None:
        if send_timeout_seconds <= 0:
            raise ValueError("The event send timeout must be positive.")
        self.send_timeout_seconds = send_timeout_seconds
        self.content = content
        super().__init__(
            content,
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def bounded_send(message: Message) -> None:
            async with asyncio.timeout(self.send_timeout_seconds):
                await send(message)

        try:
            await super().__call__(scope, receive, bounded_send)
        finally:
            async with aclosing(self.content):
                pass
