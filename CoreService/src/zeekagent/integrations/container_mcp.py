"""Carry native MCP sessions over an owned Linux container's bounded duplex stream."""

import asyncio
import json
import socket
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import mcp_types
from fastmcp.client.transports.base import ClientTransport, TransportOptions
from mcp import ClientSession
from mcp.shared.message import SessionMessage

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.integrations.container_engine import (
    connect_engine,
    container_options,
    service_label,
    verify_container,
)
from zeekagent.integrations.container_process import joined_thread


@dataclass(frozen=True)
class ContainerMcpSpec:
    settings: SandboxSettings
    root: Path
    cwd: Path
    data_dir: Path
    operation_id: str
    environment_id: str
    read_only: bool = True


def mcp_options(
    spec: ContainerMcpSpec, argv: list[str], environment: dict[str, str]
) -> dict[str, Any]:
    options = container_options(
        spec.settings,
        spec.root,
        spec.cwd,
        argv,
        spec.environment_id,
        service_label(spec.data_dir),
        spec.operation_id,
        1,
    )
    request = json.loads(options["command"][0])
    request.update(stdio=True, timeout_seconds=None, environment=environment)
    options["command"] = [json.dumps(request, ensure_ascii=True)]
    options["stdin_open"] = True
    options["use_config_proxy"] = False
    options["log_config"] = {"type": "none", "config": {}}
    options["volumes"][str(spec.root)]["mode"] = "ro" if spec.read_only else "rw"
    return options


class ContainerMcpChannel:
    def __init__(
        self,
        spec: ContainerMcpSpec,
        argv: list[str],
        environment: dict[str, str],
        max_bytes: int,
        connect: Callable[[SandboxSettings], Any] | None = None,
        write_timeout: float = 120,
    ):
        self.spec, self.argv, self.environment, self.max_bytes, self.connect = (
            spec,
            argv,
            environment,
            max_bytes,
            connect or connect_engine,
        )
        self.client: Any = None
        self.container: Any = None
        self.stream: Any = None
        self.socket: Any = None
        self.closed = False
        self.write_timeout = write_timeout

    async def acquire(
        self, attribute: str, function: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> None:
        task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
        try:
            value = await asyncio.shield(task)
        except asyncio.CancelledError:
            with anyio.CancelScope(shield=True):
                setattr(self, attribute, await task)
            raise
        setattr(self, attribute, value)

    async def open(self) -> None:
        await self.acquire("client", self.connect, self.spec.settings)
        options = await joined_thread(mcp_options, self.spec, self.argv, self.environment)
        await self.acquire("container", self.client.containers.create, **options)
        await joined_thread(
            verify_container,
            self.container,
            service_label(self.spec.data_dir),
            self.spec.operation_id,
            self.spec.environment_id,
        )
        await self.acquire(
            "stream",
            self.container.attach_socket,
            params={"stdin": 1, "stdout": 1, "stderr": 1, "stream": 1, "logs": 1, "detachKeys": ""},
        )
        # Docker returns SocketIO on Unix and a socket-like named-pipe adapter on Windows.
        self.socket = getattr(self.stream, "_sock", self.stream)
        if hasattr(self.socket, "settimeout"):
            self.socket.settimeout(1)
        await joined_thread(self.container.start)

    def read_exact(self, size: int) -> bytes:
        result = bytearray()
        while len(result) < size and not self.closed:
            try:
                value = self.socket.recv(size - len(result))
            except TimeoutError:
                continue
            except OSError:
                if self.closed:
                    return b""
                raise
            if not value:
                if result and not self.closed:
                    raise OSError("The container closed an incomplete stream frame.")
                return b""
            result.extend(value)
        return bytes(result)

    def read_frame(self) -> tuple[int, bytes] | None:
        header = self.read_exact(8)
        if not header or self.closed:
            return None
        if len(header) != 8 or header[0] not in {1, 2} or header[1:4] != b"\0\0\0":
            raise OSError("The container returned an invalid stream frame.")
        size = int.from_bytes(header[4:], "big")
        if size > self.max_bytes:
            raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "The MCP frame exceeds its limit.", 413)
        data = self.read_exact(size)
        if self.closed:
            return None
        if len(data) != size:
            raise OSError("The container output frame was truncated.")
        return header[0], data

    async def renew(self) -> None:
        result = await joined_thread(
            self.container.exec_run,
            [
                "/usr/local/bin/python",
                "-I",
                "-S",
                "-c",
                "import os; os.utime('/run/zeek/heartbeat', None)",
            ],
            user="0:0",
        )
        if result.exit_code != 0:
            raise OSError("The container MCP lease could not be renewed.")

    def write(self, data: bytes) -> None:
        if self.closed:
            raise OSError("The container MCP transport is closed.")
        view = memoryview(data)
        deadline = time.monotonic() + self.write_timeout
        while view and not self.closed:
            if time.monotonic() >= deadline:
                raise TimeoutError("The container MCP input could not be delivered in time.")
            try:
                count = self.socket.send(view)
            except TimeoutError:
                continue
            except OSError:
                if self.closed:
                    return
                raise
            if not count:
                raise OSError("The container MCP input closed.")
            view = view[count:]

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.socket is not None:
            with suppress(OSError, AttributeError):
                self.socket.shutdown(socket.SHUT_RDWR)
        try:
            if self.container is not None:
                await joined_thread(
                    verify_container,
                    self.container,
                    service_label(self.spec.data_dir),
                    self.spec.operation_id,
                    self.spec.environment_id,
                )
                await joined_thread(self.container.remove, force=True)
        finally:
            try:
                if self.stream is not None:
                    await joined_thread(self.stream.close)
            finally:
                if self.client is not None:
                    await joined_thread(self.client.close)


class ContainerMcpTransport(ClientTransport):
    def __init__(self, channel: ContainerMcpChannel, authorize: Callable[[], Awaitable[None]]):
        self.channel, self.authorize = channel, authorize

    @asynccontextmanager
    async def connect_session(
        self, *, transport_options: TransportOptions | None = None, **session_kwargs: Any
    ) -> AsyncIterator[ClientSession]:
        channel = self.channel
        options = transport_options or TransportOptions()
        incoming, reader = anyio.create_memory_object_stream[SessionMessage | Exception](1)
        writer, outgoing = anyio.create_memory_object_stream[SessionMessage](1)

        async def receive() -> None:
            pending = bytearray()
            stderr_bytes = 0
            async with incoming:
                while not channel.closed:
                    frame = await joined_thread(channel.read_frame)
                    if frame is None:
                        if pending and not channel.closed:
                            raise OSError("The MCP output ended inside a message.")
                        return
                    kind, data = frame
                    if kind == 2:
                        stderr_bytes += len(data)
                        if stderr_bytes > channel.max_bytes:
                            raise ServiceError(
                                ErrorCode.PAYLOAD_TOO_LARGE,
                                "The MCP stderr limit was exceeded.",
                                413,
                            )
                        continue
                    pending.extend(data)
                    while b"\n" in pending:
                        line, _, remainder = pending.partition(b"\n")
                        pending = bytearray(remainder)
                        if len(line) > channel.max_bytes:
                            raise ServiceError(
                                ErrorCode.PAYLOAD_TOO_LARGE,
                                "The MCP message exceeds its limit.",
                                413,
                            )
                        value = mcp_types.jsonrpc_message_adapter.validate_json(
                            bytes(line), by_name=False
                        )
                        await incoming.send(SessionMessage(value))
                    if len(pending) > channel.max_bytes:
                        raise ServiceError(
                            ErrorCode.PAYLOAD_TOO_LARGE, "The MCP message exceeds its limit.", 413
                        )

        async def send() -> None:
            async with outgoing:
                async for message in outgoing:
                    await self.authorize()
                    data = (
                        message.message.model_dump_json(by_alias=True, exclude_none=True).encode(
                            "utf-8"
                        )
                        + b"\n"
                    )
                    if len(data) > channel.max_bytes:
                        raise ServiceError(
                            ErrorCode.PAYLOAD_TOO_LARGE,
                            "The outgoing MCP message exceeds its limit.",
                            413,
                        )
                    await joined_thread(channel.write, data)

        async def heartbeat() -> None:
            while not channel.closed:
                await asyncio.sleep(channel.spec.settings.heartbeat_seconds)
                await self.authorize()
                await channel.renew()

        try:
            await self.authorize()
            await channel.open()
            async with reader, writer, anyio.create_task_group() as group:
                group.start_soon(receive)
                group.start_soon(send)
                group.start_soon(heartbeat)
                try:
                    async with options.session_class(
                        read_stream=reader, write_stream=writer, **session_kwargs
                    ) as session:
                        yield session
                finally:
                    group.cancel_scope.cancel()
                    with anyio.CancelScope(shield=True):
                        await channel.close()
        finally:
            with anyio.CancelScope(shield=True):
                await channel.close()

    async def close(self) -> None:
        await self.channel.close()
