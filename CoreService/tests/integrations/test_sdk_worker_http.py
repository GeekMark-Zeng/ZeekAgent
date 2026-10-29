"""Threaded SDK HTTP must preserve channel ordering, streaming, and shutdown."""

import asyncio
import base64
import importlib

import pytest

from zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_http import WorkerHTTP


class OwnerChannel:
    def __init__(self):
        self.frames = asyncio.Queue()
        self.requests = asyncio.Queue()

    async def read(self):
        return await self.frames.get()

    async def write(self, frame):
        await self.requests.put(frame)

    def respond(self, text, *, terminal=True):
        self.frames.put_nowait({"kind": "http_response", "status": 200, "headers": []})
        self.chunk(text)
        if terminal:
            self.frames.put_nowait({"kind": "http_end"})

    def chunk(self, text):
        self.frames.put_nowait(
            {"kind": "http_chunk", "data": base64.b64encode(text.encode()).decode()}
        )


@pytest.fixture(params=["httpx", "httpx2"])
def http(request):
    return importlib.import_module(request.param)


async def test_sync_stream_delivers_bytes_before_response_completes(http):
    channel = OwnerChannel()
    transport = WorkerHTTP(channel, http, allow_sync=True)
    first = asyncio.Event()
    loop = asyncio.get_running_loop()

    def consume():
        with http.Client(transport=transport.sync_transport) as client:
            with client.stream("POST", "https://model.test/chat", content=b"input") as response:
                parts = []
                for data in response.iter_bytes():
                    parts.append(data)
                    loop.call_soon_threadsafe(first.set)
                return parts

    task = asyncio.create_task(asyncio.to_thread(consume))
    try:
        request = await asyncio.wait_for(channel.requests.get(), 2)
        assert request["url"] == "https://model.test/chat"
        assert base64.b64decode(request["body"]) == b"input"
        channel.respond("first", terminal=False)
        await asyncio.wait_for(first.wait(), 2)
        assert not task.done()
        channel.chunk("second")
        channel.frames.put_nowait({"kind": "http_end"})
        assert await asyncio.wait_for(task, 2) == [b"first", b"second"]
    finally:
        transport.close()
        await asyncio.gather(task, return_exceptions=True)


async def test_early_sync_close_drains_old_frames_before_next_request(http):
    channel = OwnerChannel()
    transport = WorkerHTTP(channel, http, allow_sync=True)

    def consume():
        with http.Client(transport=transport.sync_transport) as client:
            with client.stream("GET", "https://model.test/first") as response:
                assert next(response.iter_bytes()) == b"first"
            return client.get("https://model.test/second").text

    task = asyncio.create_task(asyncio.to_thread(consume))
    try:
        await asyncio.wait_for(channel.requests.get(), 2)
        channel.respond("first", terminal=False)
        channel.chunk("unused")
        channel.frames.put_nowait({"kind": "http_end"})
        request = await asyncio.wait_for(channel.requests.get(), 2)
        assert request["url"].endswith("/second")
        channel.respond("next")
        assert await asyncio.wait_for(task, 2) == "next"
    finally:
        transport.close()
        await asyncio.gather(task, return_exceptions=True)


async def test_sync_call_on_owner_loop_is_rejected_without_deadlock(http):
    channel = OwnerChannel()
    transport = WorkerHTTP(channel, http, allow_sync=True)
    try:
        with http.Client(transport=transport.sync_transport) as client:
            with pytest.raises(RuntimeError, match="cannot block"):
                client.get("https://model.test/chat")
        assert channel.requests.empty()
    finally:
        transport.close()


async def test_shutdown_releases_waiting_sdk_thread(http):
    channel = OwnerChannel()
    transport = WorkerHTTP(channel, http, allow_sync=True)

    def request():
        with http.Client(transport=transport.sync_transport) as client:
            return client.get("https://model.test/chat")

    task = asyncio.create_task(asyncio.to_thread(request))
    await asyncio.wait_for(channel.requests.get(), 2)
    transport.close()
    result = await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)
    assert isinstance(result[0], asyncio.CancelledError)


async def test_sync_support_requires_explicit_enablement(http):
    channel = OwnerChannel()
    transport = WorkerHTTP(channel, http)
    try:

        def request():
            with http.Client(transport=transport.sync_transport) as client:
                client.get("https://model.test/chat")

        with pytest.raises(RuntimeError, match="unavailable"):
            await asyncio.to_thread(request)
        assert channel.requests.empty()
    finally:
        transport.close()


async def test_unread_response_blocks_overlapping_requests(http):
    channel = OwnerChannel()
    transport = WorkerHTTP(channel, http)
    channel.respond("first", terminal=False)
    try:
        async with http.AsyncClient(transport=transport.async_transport) as client:
            async with client.stream("GET", "https://model.test/first") as response:
                with pytest.raises(RuntimeError, match="already in use"):
                    await client.get("https://model.test/second")
                channel.frames.put_nowait({"kind": "http_end"})
                assert await response.aread() == b"first"
        assert channel.requests.qsize() == 1
    finally:
        transport.close()
