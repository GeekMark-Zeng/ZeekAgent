"""Owned, bounded MCP stdio inside the existing native read-only boundary."""

import asyncio
import json
import queue
import tempfile
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, cast

import anyio
import mcp_types
from fastmcp.client.transports.base import ClientTransport, TransportOptions
from mcp import ClientSession
from mcp.shared.message import SessionMessage

from zeekagent.integrations.native_process import NativeProcess, process_environment
from zeekagent.integrations.threads import joined_thread
from zeekagent.integrations.workspace_process import (
    probe_workspace_isolation,
    workspace_executor_binary,
    workspace_policy,
)


@dataclass(frozen=True)
class NativeMcpSpec:
    root: Path
    data_dir: Path
    argv: tuple[str, ...]
    runtime_paths: tuple[Path, ...] = ()
    denied_paths: tuple[Path, ...] = ()


class NativeMcpChannel:
    """Keep native process ownership independent of the MCP library's subprocess helpers."""

    def __init__(
        self,
        spec: NativeMcpSpec,
        max_bytes: int = 16 * 1024 * 1024,
        collect: Callable[[Path], Awaitable[None]] | None = None,
    ):
        self.spec, self.max_bytes = spec, max_bytes
        self.process: NativeProcess | None = None
        self.directory: tempfile.TemporaryDirectory[str] | None = None
        self.frames: queue.Queue[tuple[int, bytes]] = queue.Queue(maxsize=16)
        self.readers: list[threading.Thread] = []
        self.closed = False
        self.stderr_tail = b""
        self.scratch: Path | None = None
        self.collect = collect

    async def open(self) -> None:
        await probe_workspace_isolation(self.spec.root)
        try:
            await joined_thread(self._open)
        except BaseException:
            with anyio.CancelScope(shield=True):
                await self.close()
            raise

    @property
    def pid(self) -> int:
        if self.process is None:
            raise OSError("The MCP process has not started.")
        return self.process.process.pid

    def _open(self) -> None:
        spec = self.spec
        root = spec.root.resolve(strict=True)
        denied = tuple(path.resolve(strict=True) for path in spec.denied_paths)
        runtime = tuple(path.resolve(strict=True) for path in spec.runtime_paths)
        parent = (spec.data_dir / "mcp-sandboxes").resolve()
        if any(
            path.is_relative_to(blocked) for path in (root, parent, *runtime) for blocked in denied
        ):
            raise ValueError("The MCP runtime or snapshot overlaps a denied workspace.")
        parent.mkdir(parents=True, exist_ok=True)
        self.directory = tempfile.TemporaryDirectory(prefix="native-", dir=parent)
        owned = Path(self.directory.name).resolve(strict=True)
        if owned.parent != parent:
            raise ValueError("The MCP scratch escaped its owner.")
        self.scratch = owned / "scratch"
        self.scratch.mkdir()
        policy = cast(
            dict[str, Any],
            workspace_policy(
                list(spec.argv), root, root, self.scratch, 1, read_only=True, denied_paths=denied
            ),
        )
        # The owning job and MCP call deadlines bound execution. There is no task deadline.
        policy["process"]["timeout"] = 0
        policy["filesystem"]["readonlyPaths"].extend(str(path) for path in runtime)
        config = owned / "policy.json"
        config.write_text(json.dumps(policy), encoding="utf-8")
        self.process = NativeProcess(
            [str(workspace_executor_binary()), str(config)],
            root,
            process_environment(),
            duplex=True,
        )
        for kind, stream in ((1, self.process.process.stdout), (2, self.process.process.stderr)):
            assert stream is not None
            reader = threading.Thread(target=self._read, args=(kind, stream), daemon=True)
            self.readers.append(reader)
            reader.start()

    def _read(self, kind: int, stream: BinaryIO) -> None:
        try:
            while not self.closed:
                data = stream.read1(65536)  # type: ignore[attr-defined]
                if not data:
                    break
                if kind == 2:
                    # Keep a bounded diagnostic tail even if session teardown wins
                    # the race with protocol delivery. It is never a protocol frame.
                    self.stderr_tail = (self.stderr_tail + data)[-4096:]
                while not self.closed:
                    try:
                        self.frames.put((kind, data), timeout=0.1)
                        break
                    except queue.Full:
                        continue
        except (OSError, ValueError):
            pass

    def read_frame(self) -> tuple[int, bytes] | None:
        while not self.closed:
            try:
                return self.frames.get(timeout=0.1)
            except queue.Empty:
                if (
                    self.process is not None
                    and self.process.exited()
                    and not any(reader.is_alive() for reader in self.readers)
                ):
                    return None
        return None

    def write(self, data: bytes) -> None:
        if self.closed or self.process is None or len(data) > self.max_bytes:
            raise OSError("The MCP input is closed or exceeds the message boundary.")
        stream = self.process.process.stdin
        assert stream is not None
        stream.write(data)
        stream.flush()

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.process is not None:
            await joined_thread(self.process.close)
        for reader in self.readers:
            await joined_thread(reader.join, 5)
        if self.directory is not None:
            try:
                if self.collect is not None and self.scratch is not None:
                    await self.collect(self.scratch)
            finally:
                await joined_thread(self.directory.cleanup)


class NativeMcpTransport(ClientTransport):
    def __init__(self, channel: NativeMcpChannel, authorize: Callable[[], Awaitable[None]]):
        self.channel, self.authorize = channel, authorize

    @asynccontextmanager
    async def connect_session(
        self, *, transport_options: TransportOptions | None = None, **session_kwargs: Any
    ) -> AsyncIterator[ClientSession]:
        options = transport_options or TransportOptions()
        channel = self.channel
        incoming, reader = anyio.create_memory_object_stream[SessionMessage | Exception](1)
        writer, outgoing = anyio.create_memory_object_stream[SessionMessage](1)

        async def receive() -> None:
            pending = bytearray()
            stderr_bytes = 0
            async with incoming:
                while not channel.closed:
                    frame = await joined_thread(channel.read_frame)
                    if frame is None:
                        if pending:
                            raise OSError("The MCP process closed an incomplete message.")
                        return
                    kind, data = frame
                    if kind == 2:
                        stderr_bytes += len(data)
                        if stderr_bytes > channel.max_bytes:
                            raise OSError("The MCP stderr exceeded its byte limit.")
                        continue
                    pending.extend(data)
                    while b"\n" in pending:
                        line, _, rest = pending.partition(b"\n")
                        pending = bytearray(rest)
                        if len(line) > channel.max_bytes:
                            raise OSError("The MCP response exceeded its byte limit.")
                        await incoming.send(
                            SessionMessage(
                                mcp_types.jsonrpc_message_adapter.validate_json(
                                    bytes(line), by_name=False
                                )
                            )
                        )
                    if len(pending) > channel.max_bytes:
                        raise OSError("The MCP response exceeded its byte limit.")

        async def send() -> None:
            async with outgoing:
                async for message in outgoing:
                    await self.authorize()
                    data = message.message.model_dump_json(
                        by_alias=True, exclude_none=True
                    ).encode()
                    await joined_thread(channel.write, data + b"\n")

        async def monitor() -> None:
            while not channel.closed:
                await asyncio.sleep(0.5)
                await self.authorize()

        try:
            await self.authorize()
            await channel.open()
            async with reader, writer, anyio.create_task_group() as group:
                group.start_soon(receive)
                group.start_soon(send)
                group.start_soon(monitor)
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
