"""Container stdio acquisition and partial reads have deterministic cancellation ownership."""

import asyncio
import socket
import threading
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from tests.integrations.mcp_container_engine import DuplexEngine
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.modules.capabilities.mcp.internal.integrations.container_mcp import (
    ContainerMcpChannel,
    ContainerMcpSpec,
    ContainerMcpTransport,
)


def spec(tmp_path):
    return ContainerMcpSpec(
        SandboxSettings(enabled=True, image="sha256:" + "a" * 64),
        tmp_path,
        tmp_path,
        tmp_path,
        "operation",
        "zeek-mcp-test",
    )


async def test_disconnect_drains_interrupted_authorization_without_writing(tmp_path):
    channel = ContainerMcpChannel(spec(tmp_path), ["python"], {}, 1024)
    reading, released = asyncio.Event(), asyncio.Event()
    closed = threading.Event()
    writes = []

    async def opened():
        pass

    async def close():
        channel.closed = True
        closed.set()

    def read_frame():
        assert closed.wait(3)
        return None

    channel.open = opened
    channel.close = close
    channel.write = writes.append
    channel.read_frame = read_frame

    async def authorize():
        if not sending:
            return
        reading.set()
        try:
            await asyncio.Event().wait()
        finally:
            # Returning a database lease needs an async checkpoint even during teardown.
            await asyncio.sleep(0)
            released.set()

    @asynccontextmanager
    async def session(*, read_stream, write_stream):
        yield write_stream

    sending = False
    transport = ContainerMcpTransport(channel, authorize)
    async with asyncio.timeout(3):
        async with transport.connect_session(
            transport_options=SimpleNamespace(session_class=session)
        ) as stream:
            sending = True
            await stream.send(object())
            await reading.wait()
    assert released.is_set() and not writes


async def test_closing_a_partial_frame_returns_eof(tmp_path):
    channel = ContainerMcpChannel(spec(tmp_path), ["python"], {}, 1024)
    left, right = socket.socketpair()
    blocked = threading.Event()
    received = 0

    def receive(size):
        nonlocal received
        if received:
            blocked.set()
        data = left.recv(size)
        received += len(data)
        return data

    channel.socket = SimpleNamespace(recv=receive, shutdown=left.shutdown)
    channel.stream = left
    read = asyncio.create_task(asyncio.to_thread(channel.read_frame))
    try:
        right.sendall(b"\x01\x00")
        assert await asyncio.to_thread(blocked.wait, 2)
        await channel.close()
        assert await asyncio.wait_for(read, 2) is None
    finally:
        right.close()
        await channel.close()


async def test_closing_a_blocked_writer_releases_its_thread(tmp_path):
    channel = ContainerMcpChannel(spec(tmp_path), ["python"], {}, 1024)
    blocked, closed = threading.Event(), threading.Event()
    sent = bytearray()

    def send(data):
        if not sent:
            sent.extend(data[:3])
            return 3
        blocked.set()
        assert closed.wait(5)
        raise OSError("The socket was shut down")

    channel.socket = SimpleNamespace(send=send, shutdown=lambda _: closed.set())
    task = asyncio.create_task(asyncio.to_thread(channel.write, b"partial message"))
    try:
        assert await asyncio.to_thread(blocked.wait, 2)
        await channel.close()
        await asyncio.wait_for(task, 2)
        assert sent == b"par"
    finally:
        closed.set()
        await channel.close()
        await asyncio.gather(task, return_exceptions=True)


async def test_cancelled_container_creation_is_still_removed(tmp_path):
    entered, release = threading.Event(), threading.Event()

    class SlowEngine(DuplexEngine):
        def create(self, **options):
            entered.set()
            assert release.wait(5)
            return super().create(**options)

    engine = SlowEngine()
    channel = ContainerMcpChannel(spec(tmp_path), ["python"], {}, 1024, connect=lambda _: engine)

    async def authorize():
        pass

    async def connect():
        async with ContainerMcpTransport(channel, authorize).connect_session():
            raise AssertionError("Cancelled startup must not establish a session")

    task = asyncio.create_task(connect())
    try:
        assert await asyncio.to_thread(entered.wait, 2)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert engine.created[0].removed and engine.closed
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        for container in engine.created:
            container.client_socket.close()
