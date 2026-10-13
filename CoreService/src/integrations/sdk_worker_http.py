"""Bridge owned synchronous and asynchronous SDK clients onto one worker channel."""

import asyncio
import base64
import threading
from concurrent.futures import Future
from typing import Any


class WorkerHTTP:
    """Keep all channel I/O on its event loop, including threaded native SDK calls."""

    def __init__(self, channel: Any, http: Any, *, allow_sync: bool = False) -> None:
        self.channel = channel
        self.loop = asyncio.get_running_loop()
        self.thread_id = threading.get_ident()
        self.closed = False
        self.busy = False
        self.pending: set[Future[Any]] = set()
        self.lock = threading.Lock()
        owner = self

        class ResponseStream(http.AsyncByteStream):  # type: ignore[misc]
            def __init__(self) -> None:
                self.ended = False

            async def next_chunk(self) -> bytes | None:
                if self.ended:
                    return None
                frame = await channel.read()
                if frame["kind"] == "http_end":
                    self.ended = True
                    owner.busy = False
                    return None
                if frame["kind"] != "http_chunk":
                    raise RuntimeError("Provider transport ended without a response.")
                return base64.b64decode(frame["data"], validate=True)

            async def __aiter__(self) -> Any:
                while (chunk := await self.next_chunk()) is not None:
                    yield chunk

            async def aclose(self) -> None:
                # A following request must not consume unread frames from this response.
                while not owner.closed and not self.ended:
                    await self.next_chunk()

        class AsyncTransport(http.AsyncBaseTransport):  # type: ignore[misc]
            async def handle_async_request(self, request: Any) -> Any:
                if owner.closed or owner.busy:
                    raise RuntimeError("The worker HTTP channel is closed or already in use.")
                owner.busy = True
                await channel.write(
                    {
                        "kind": "http_request",
                        "method": request.method,
                        "url": str(request.url),
                        "headers": list(request.headers.multi_items()),
                        "body": base64.b64encode(await request.aread()).decode(),
                    }
                )
                frame = await channel.read()
                if frame["kind"] != "http_response":
                    raise RuntimeError("Provider transport refused the request.")
                return http.Response(
                    frame["status"], headers=frame["headers"], stream=ResponseStream()
                )

        class SyncStream(http.SyncByteStream):  # type: ignore[misc]
            def __init__(self, response: Any) -> None:
                self.response = response

            def __iter__(self) -> Any:
                while (chunk := owner.call(self.response.stream.next_chunk)) is not None:
                    yield chunk

            def close(self) -> None:
                if not owner.closed:
                    owner.call(self.response.aclose)

        class SyncTransport(http.BaseTransport):  # type: ignore[misc]
            def handle_request(self, request: Any) -> Any:
                if not allow_sync:
                    raise RuntimeError("Synchronous provider requests are unavailable.")
                request.read()
                response = owner.call(owner.async_transport.handle_async_request, request)
                return http.Response(
                    response.status_code, headers=response.headers, stream=SyncStream(response)
                )

        self.async_transport = AsyncTransport()
        self.sync_transport = SyncTransport()

    def call(self, function: Any, *args: Any) -> Any:
        if threading.get_ident() == self.thread_id:
            raise RuntimeError("Synchronous SDK HTTP cannot block the worker event loop.")
        with self.lock:
            if self.closed:
                raise RuntimeError("The worker HTTP channel is closed.")
            future = asyncio.run_coroutine_threadsafe(function(*args), self.loop)
            self.pending.add(future)
        try:
            return future.result()
        finally:
            with self.lock:
                self.pending.discard(future)

    def close(self) -> None:
        with self.lock:
            self.closed = True
            for future in self.pending:
                future.cancel()
