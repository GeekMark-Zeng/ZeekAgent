"""Run the real proxy peer against local TCP servers without claiming Docker isolation."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from zeekagent.domain.container_network import EgressLimits, NetworkTarget
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.processes.internal.integrations import (
    container_proxy_peer as container_proxy_peer,
)
from zeekagent.modules.capabilities.processes.internal.integrations.container_egress import (
    EgressBridge,
    ProxyChannel,
)
from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    creation_flags,
)
from zeekagent.modules.contracts.internal.integrations.threads import joined_thread


class PeerProcess(ProxyChannel):
    def __init__(self, client, container, limits, *, ready_file=None):
        super().__init__(client, container, limits)
        self.ready_file = ready_file

    async def open(self):
        self.process = await joined_thread(
            subprocess.Popen,
            [
                sys._base_executable,
                "-I",
                "-S",
                "-u",
                str(Path(container_proxy_peer.__file__)),
                json.dumps(
                    {"max_connections": self.limits.max_connections, "ready_file": self.ready_file}
                ),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creation_flags(),
        )

    def read_frame(self):
        line = self.process.stdout.readline(65537)
        return (1, line) if line else None

    def write(self, data):
        self.process.stdin.write(data)
        self.process.stdin.flush()

    async def close(self):
        if self.closed:
            return
        self.closed = True
        await joined_thread(self.process.stdin.close)
        try:
            await joined_thread(self.process.wait, timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            await joined_thread(self.process.wait)
        self.process.stdout.close()
        self.process.stderr.close()


@pytest.fixture
async def proxy(request):
    received = []
    writers = []

    async def echo(reader, writer):
        writers.append(writer)
        try:
            while data := await reader.read(32768):
                received.append(data)
                writer.write(data)
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(echo, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    settings = getattr(request, "param", {})
    target = NetworkTarget(host="127.0.0.1", port=port, allow_private=settings.get("private", True))
    limits = EgressLimits(max_transfer_bytes=settings.get("max_bytes", 64 * 1024 * 1024))
    allowed = [True]

    async def authorize(value):
        assert value == target
        if not allowed[0]:
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "Revoked target", 403)

    channel = PeerProcess(None, None, limits)
    bridge = EgressBridge(channel, [target], authorize, limits)
    try:
        await bridge.start()
        yield bridge, target, received, allowed
    finally:
        await bridge.close()
        server.close()
        await server.wait_closed()
        for writer in writers:
            writer.close()
            await writer.wait_closed()
        assert channel.process.poll() is not None


async def tunnel(bridge, target):
    reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port)
    writer.write(f"CONNECT {target.host}:{target.port} HTTP/1.1\r\n\r\n".encode())
    await writer.drain()
    async with asyncio.timeout(5):
        response = await reader.readuntil(b"\r\n\r\n")
    return reader, writer, response


async def test_connect_proxy_preserves_bidirectional_bytes(proxy):
    bridge, target, received, _ = proxy
    reader, writer, response = await tunnel(bridge, target)
    try:
        assert response == b"HTTP/1.1 200 Connection Established\r\n\r\n"
        data = bytes(range(256)) * 300
        writer.write(data)
        await writer.drain()
        async with asyncio.timeout(5):
            assert await reader.readexactly(len(data)) == data
        assert b"".join(received) == data
        bridge.check()
    finally:
        writer.close()
        await writer.wait_closed()


@pytest.mark.parametrize("proxy", [{"private": False}], indirect=True)
async def test_public_target_grant_does_not_allow_loopback_dns_addresses(proxy):
    bridge, target, received, _ = proxy
    reader, writer, response = await tunnel(bridge, target)
    try:
        assert response.startswith(b"HTTP/1.1 403") and received == []
        assert await reader.read() == b""
    finally:
        writer.close()
        await writer.wait_closed()


async def test_undeclared_port_is_denied_before_connecting(proxy):
    bridge, target, received, _ = proxy
    denied = target.model_copy(update={"port": 1 if target.port != 1 else 2})
    reader, writer, response = await tunnel(bridge, denied)
    try:
        assert response.startswith(b"HTTP/1.1 403") and received == []
    finally:
        writer.close()
        await writer.wait_closed()


async def test_revocation_stops_an_existing_tunnel_before_more_bytes_leave(proxy):
    bridge, target, received, allowed = proxy
    reader, writer, response = await tunnel(bridge, target)
    try:
        assert response.startswith(b"HTTP/1.1 200")
        writer.write(b"first")
        await writer.drain()
        assert await reader.readexactly(5) == b"first"
        allowed[0] = False
        writer.write(b"revoked")
        await writer.drain()
        async with asyncio.timeout(5):
            assert await reader.read() == b""
        assert b"".join(received) == b"first"
    finally:
        writer.close()
        await writer.wait_closed()


async def test_http_proxy_rewrites_authority_and_drops_proxy_credentials(proxy):
    bridge, target, received, _ = proxy
    reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port)
    try:
        writer.write(
            (
                f"GET http://{target.host}:{target.port}/path?q=1 HTTP/1.1\r\n"
                "Host: different.example\r\nProxy-Authorization: secret\r\nX-Value: kept\r\n\r\n"
            ).encode()
        )
        await writer.drain()
        async with asyncio.timeout(5):
            data = await reader.readuntil(b"\r\n\r\n")
        assert (
            data
            == (
                f"GET /path?q=1 HTTP/1.1\r\nHost: {target.host}:{target.port}\r\n"
                "Connection: close\r\nX-Value: kept\r\n\r\n"
            ).encode()
        )
        assert b"".join(received) == data
    finally:
        writer.close()
        await writer.wait_closed()


@pytest.mark.parametrize("proxy", [{"max_bytes": 3}], indirect=True)
async def test_upload_over_transfer_limit_is_stopped_before_remote_dispatch(proxy):
    bridge, target, received, _ = proxy
    reader, writer, response = await tunnel(bridge, target)
    try:
        assert response.startswith(b"HTTP/1.1 200")
        writer.write(b"over-limit")
        await writer.drain()
        async with asyncio.timeout(5):
            with pytest.raises(ServiceError) as limited:
                await asyncio.shield(bridge.task)
        assert limited.value.code == ErrorCode.PAYLOAD_TOO_LARGE
        assert received == []
    finally:
        writer.close()
        await writer.wait_closed()
