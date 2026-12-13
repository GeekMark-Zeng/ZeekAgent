"""Carry native MCP sessions over an owned Linux container's bounded duplex stream."""

import asyncio
import json
import socket
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from typing import Any

import anyio
import mcp_types
from fastmcp.client.transports.base import ClientTransport, TransportOptions
from mcp import ClientSession
from mcp.shared.message import SessionMessage

from zeekagent.domain.container_network import NetworkTarget
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.modules.capabilities.mcp.api.container_mcp import (
    ContainerMcpSpec as ContainerMcpSpec,
)
from zeekagent.modules.capabilities.processes.api.container_egress import EgressBridge, ProxyChannel
from zeekagent.modules.capabilities.processes.api.container_engine import (
    connect_engine,
    container_options,
    service_label,
    verify_container,
)
from zeekagent.modules.capabilities.processes.api.container_stream import ContainerStream
from zeekagent.modules.contracts.api.cleanup import complete_cleanup
from zeekagent.modules.contracts.api.threads import joined_thread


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
    if spec.network_targets:
        request["proxy"] = True
    options["command"] = [json.dumps(request, ensure_ascii=True)]
    options["stdin_open"] = True
    options["use_config_proxy"] = False
    options["log_config"] = {"type": "none", "config": {}}
    options["volumes"][str(spec.root)]["mode"] = "ro" if spec.read_only else "rw"
    return options


class ContainerMcpChannel(ContainerStream):
    def __init__(
        self,
        spec: ContainerMcpSpec,
        argv: list[str],
        environment: dict[str, str],
        max_bytes: int,
        connect: Callable[[SandboxSettings], Any] | None = None,
        write_timeout: float = 120,
    ):
        super().__init__(max_bytes, write_timeout)
        self.spec, self.argv, self.environment, self.max_bytes, self.connect = (
            spec,
            argv,
            environment,
            max_bytes,
            connect or connect_engine,
        )
        self.client: Any = None
        self.container: Any = None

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
        self.proxy: EgressBridge | None = None

    async def _authorize(self) -> None:
        # AnyIO keeps cancelling a closing task group at every await. Let the check
        # receive one cancellation and return its database connection before exit.
        async def check() -> None:
            await self.authorize()

        await anyio.lowlevel.checkpoint_if_cancelled()
        pending = asyncio.create_task(check())
        try:
            await asyncio.shield(pending)
        except asyncio.CancelledError:
            pending.cancel()

            async def drain() -> None:
                await asyncio.gather(pending, return_exceptions=True)

            with anyio.CancelScope(shield=True):
                await complete_cleanup(drain())
            raise
        await anyio.lowlevel.checkpoint_if_cancelled()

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
                    await self._authorize()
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
                await self._authorize()
                if self.proxy is not None:
                    self.proxy.check()
                await channel.renew()

        try:
            await self._authorize()
            await channel.open()
            if channel.spec.network_targets:

                async def authorize_target(target: NetworkTarget) -> None:
                    await self._authorize()

                self.proxy = EgressBridge(
                    ProxyChannel(
                        channel.client, channel.container, channel.spec.settings.network_limits
                    ),
                    list(channel.spec.network_targets),
                    authorize_target,
                    channel.spec.settings.network_limits,
                )
                await self.proxy.start()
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
                        await self.close()
        finally:
            with anyio.CancelScope(shield=True):
                await self.close()

    async def close(self) -> None:
        try:
            if self.proxy is not None:
                await self.proxy.close()
        finally:
            await self.channel.close()
