"""Bounded Docker stream framing shared by owned MCP and proxy channels."""

import asyncio
import time
from collections.abc import Callable
from typing import Any

import anyio

from zeekagent.domain.errors import ErrorCode, ServiceError


class ContainerStream:
    def __init__(self, max_bytes: int, write_timeout: float = 120) -> None:
        self.max_bytes, self.write_timeout = max_bytes, write_timeout
        self.stream: Any = None
        self.socket: Any = None
        self.closed = False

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
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE, "The container frame exceeds its limit.", 413
            )
        data = self.read_exact(size)
        if self.closed:
            return None
        if len(data) != size:
            raise OSError("The container output frame was truncated.")
        return header[0], data

    def write(self, data: bytes) -> None:
        if self.closed:
            raise OSError("The container transport is closed.")
        view = memoryview(data)
        deadline = time.monotonic() + self.write_timeout
        while view and not self.closed:
            if time.monotonic() >= deadline:
                raise TimeoutError("The container input could not be delivered in time.")
            try:
                count = self.socket.send(view)
            except TimeoutError:
                continue
            except OSError:
                if self.closed:
                    return
                raise
            if not count:
                raise OSError("The container input closed.")
            view = view[count:]
