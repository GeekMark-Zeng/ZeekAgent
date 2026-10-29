"""SSE wire encoding and bounded network sends using FastAPI's native encoder."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing

from fastapi.sse import EventSourceResponse, format_sse_event
from starlette.types import Message, Receive, Scope, Send

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.storage.api.event_log import EventLog, EventScope


async def event_bytes(
    log: EventLog, scope: EventScope, cursor: str, *, heartbeat_seconds: float
) -> AsyncGenerator[bytes, None]:
    stream = log.follow(scope, cursor, heartbeat_seconds=heartbeat_seconds)
    try:
        async with aclosing(stream):
            async for item in stream:
                if item is None:
                    yield format_sse_event(comment="keep-alive")
                else:
                    event, event_cursor = item
                    yield format_sse_event(
                        data_str=canonical_json(event.model_dump(mode="json")),
                        event=event.type,
                        id=event_cursor,
                    )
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
