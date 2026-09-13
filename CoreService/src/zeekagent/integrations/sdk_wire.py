"""Bounded JSON framing shared with standalone SDK workers; standard library only."""

import asyncio
import json
import struct
from typing import Any

MAX_FRAME = 32 * 1024 * 1024


class Channel:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer
        self.lock = asyncio.Lock()

    async def read(self) -> dict[str, Any]:
        size = struct.unpack("!I", await self.reader.readexactly(4))[0]
        if size > MAX_FRAME:
            raise ValueError("SDK frame exceeds its limit.")
        value = json.loads(await self.reader.readexactly(size))
        if not isinstance(value, dict):
            raise ValueError("SDK frames must be objects.")
        return value

    async def write(self, value: dict[str, Any]) -> None:
        data = json.dumps(value, allow_nan=False, ensure_ascii=True).encode()
        if len(data) > MAX_FRAME:
            raise ValueError("SDK frame exceeds its limit.")
        async with self.lock:
            self.writer.write(struct.pack("!I", len(data)) + data)
            await self.writer.drain()
