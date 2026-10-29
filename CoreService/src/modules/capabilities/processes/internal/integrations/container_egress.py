"""Relay approved container proxy streams through DNS-checked host network connections."""

import asyncio
import base64
import contextlib
import json
import socket
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpcore

from zeekagent.domain.container_network import EgressLimits, NetworkTarget
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.processes.internal.integrations.container_stream import (
    ContainerStream,
)
from zeekagent.modules.capabilities.web.api.web_transport import CheckedBackend
from zeekagent.modules.contracts.api.threads import joined_thread

CHUNK_SIZE = 32 * 1024
FRAME_LIMIT = 64 * 1024
AuthorizeTarget = Callable[[NetworkTarget], Awaitable[None]]


class ProxyChannel(ContainerStream):
    def __init__(self, client: Any, container: Any, limits: EgressLimits):
        super().__init__(FRAME_LIMIT, min(10, limits.idle_timeout_seconds))
        self.client, self.container, self.limits = client, container, limits

    async def open(self) -> None:
        source = await asyncio.to_thread(
            Path(__file__).with_name("container_proxy_peer.py").read_text, encoding="utf-8"
        )
        created = await joined_thread(
            self.client.api.exec_create,
            self.container.id,
            cmd=[
                "/usr/local/bin/python",
                "-I",
                "-S",
                "-u",
                "-c",
                source,
                json.dumps(
                    {
                        "max_connections": self.limits.max_connections,
                        "ready_file": "/run/zeek/proxy.json",
                    }
                ),
            ],
            stdin=True,
            stdout=True,
            stderr=True,
            tty=False,
            user="0:0",
        )
        await self.acquire("stream", self.client.api.exec_start, created["Id"], socket=True)
        self.socket = getattr(self.stream, "_sock", self.stream)
        if hasattr(self.socket, "settimeout"):
            self.socket.settimeout(1)

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.socket is not None:
            with contextlib.suppress(OSError, AttributeError):
                self.socket.shutdown(socket.SHUT_RDWR)
        if self.stream is not None:
            await joined_thread(self.stream.close)


class EgressBridge:
    def __init__(
        self,
        channel: ProxyChannel,
        targets: list[NetworkTarget],
        authorize: AuthorizeTarget,
        limits: EgressLimits,
    ) -> None:
        self.channel, self.authorize, self.limits = channel, authorize, limits
        self.targets = {(item.host, item.port): item for item in targets}
        self.streams: dict[int, httpcore.AsyncNetworkStream] = {}
        self.connections: dict[int, asyncio.Task[None]] = {}
        self.connection_targets: dict[int, NetworkTarget] = {}
        self.transferred: dict[int, int] = {}
        self.output_lock = asyncio.Lock()
        self.ready = asyncio.Event()
        self.port: int | None = None
        self.task: asyncio.Task[None] | None = None
        self.last_identifier = 0
        self.closing = False
        self.failure: BaseException | None = None

    def connection_done(self, identifier: int, task: asyncio.Task[None]) -> None:
        self.connections.pop(identifier, None)
        self.connection_targets.pop(identifier, None)
        if not task.cancelled() and (error := task.exception()) is not None:
            self.failure = error

    def check(self) -> None:
        if self.failure is not None:
            raise OSError("A proxy connection could not be settled.") from self.failure
        if self.task is not None and self.task.done() and not self.closing:
            self.task.result()
            raise OSError("The proxy control stream stopped.")

    async def send(self, value: dict[str, Any]) -> None:
        data = json.dumps(value, separators=(",", ":")).encode() + b"\n"
        if len(data) > FRAME_LIMIT:
            raise ValueError("Proxy control frame exceeded its limit.")
        async with self.output_lock:
            await joined_thread(self.channel.write, data)

    def charge(self, identifier: int, size: int) -> None:
        count = self.transferred.get(identifier, 0) + size
        if count > self.limits.max_transfer_bytes:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE, "The proxy transfer limit was exceeded.", 413
            )
        self.transferred[identifier] = count

    async def tunnel(self, identifier: int, target: NetworkTarget) -> None:
        stream = None
        try:

            async def authorize() -> None:
                await self.authorize(target)

            stream = await CheckedBackend(target.allow_private, authorize=authorize).connect_tcp(
                target.host, target.port, timeout=self.limits.idle_timeout_seconds
            )
            self.streams[identifier] = stream
            await self.send({"kind": "opened", "id": identifier})
            while data := await stream.read(CHUNK_SIZE, timeout=self.limits.idle_timeout_seconds):
                await self.authorize(target)
                self.charge(identifier, len(data))
                await self.send(
                    {
                        "kind": "data",
                        "id": identifier,
                        "data": base64.b64encode(data).decode("ascii"),
                    }
                )
        except (
            OSError,
            TimeoutError,
            ServiceError,
            httpcore.NetworkError,
            httpcore.TimeoutException,
        ):
            pass
        finally:
            self.streams.pop(identifier, None)
            self.transferred.pop(identifier, None)
            if stream is not None:
                await stream.aclose()
            with contextlib.suppress(OSError):
                await self.send({"kind": "closed", "id": identifier})

    async def dispatch(self, value: dict[str, Any]) -> None:
        if value.get("kind") == "ready":
            if (
                self.ready.is_set()
                or type(value.get("port")) is not int
                or not 1 <= value["port"] <= 65535
            ):
                raise ValueError("Invalid proxy readiness frame.")
            self.ready.set()
            self.port = value["port"]
            return
        identifier = value.get("id")
        if type(identifier) is not int or identifier < 1:
            raise ValueError("Invalid proxy connection identity.")
        if value.get("kind") == "open":
            if identifier <= self.last_identifier:
                raise ValueError("A proxy connection identity was reused.")
            self.last_identifier = identifier
            proposed = NetworkTarget(host=value["host"], port=value["port"])
            target = self.targets.get((proposed.host, proposed.port))
            if target is None or len(self.connections) >= self.limits.max_connections:
                await self.send({"kind": "closed", "id": identifier})
                return
            task = asyncio.create_task(self.tunnel(identifier, target))
            self.connection_targets[identifier] = target
            self.connections[identifier] = task
            task.add_done_callback(lambda done: self.connection_done(identifier, done))
        elif value.get("kind") == "close":
            if stopped_task := self.connections.get(identifier):
                stopped_task.cancel()
        elif value.get("kind") == "data":
            stream = self.streams.get(identifier)
            if stream is None:
                await self.send({"kind": "closed", "id": identifier})
                return
            data = base64.b64decode(value["data"], validate=True)
            if len(data) > CHUNK_SIZE:
                raise ValueError("Proxy data exceeded its limit.")
            self.charge(identifier, len(data))
            # Targets are immutable per bridge; the receiving stream owns the reviewed destination.
            task = self.connections[identifier]
            await self.send_to_target(identifier, stream, data, task)
        else:
            raise ValueError("Unknown proxy control frame.")

    async def send_to_target(
        self,
        identifier: int,
        stream: httpcore.AsyncNetworkStream,
        data: bytes,
        task: asyncio.Task[None],
    ) -> None:
        try:
            target = self.connection_targets[identifier]
            await self.authorize(target)
            await stream.write(data, timeout=self.limits.idle_timeout_seconds)
        except (OSError, ServiceError, httpcore.NetworkError, httpcore.TimeoutException):
            task.cancel()

    async def pump(self) -> None:
        pending = bytearray()
        try:
            while frame := await joined_thread(self.channel.read_frame):
                if frame[0] != 1:
                    raise OSError("The proxy peer reported an error.")
                pending.extend(frame[1])
                while b"\n" in pending:
                    line, _, remainder = pending.partition(b"\n")
                    pending = bytearray(remainder)
                    if len(line) > FRAME_LIMIT:
                        raise ValueError("Proxy control frame exceeded its limit.")
                    await self.dispatch(json.loads(line))
                if len(pending) > FRAME_LIMIT:
                    raise ValueError("Proxy control frame exceeded its limit.")
            if not self.closing:
                raise OSError("The proxy control stream closed unexpectedly.")
        finally:
            tasks = list(self.connections.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def start(self) -> None:
        await self.channel.open()
        self.task = asyncio.create_task(self.pump())
        waiting = asyncio.create_task(self.ready.wait())
        try:
            done, _ = await asyncio.wait(
                [self.task, waiting], timeout=10, return_when=asyncio.FIRST_COMPLETED
            )
            if self.task in done:
                self.task.result()
            if not self.ready.is_set():
                raise TimeoutError("The proxy peer did not become ready.")
        finally:
            waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)

    async def close(self) -> None:
        self.closing = True
        await self.channel.close()
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
