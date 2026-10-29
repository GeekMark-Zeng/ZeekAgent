"""MCP framing over the shared owned native stdio boundary."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import anyio
import mcp_types
from fastmcp.client.transports.base import ClientTransport, TransportOptions
from mcp import ClientSession
from mcp.shared.message import SessionMessage

from zeekagent.modules.capabilities.mcp.internal.integrations.native_stdio import (
    NativeStdioChannel as NativeMcpChannel,
)
from zeekagent.modules.capabilities.mcp.internal.integrations.native_stdio import NativeStdioSpec
from zeekagent.modules.contracts.api.threads import joined_thread


@dataclass(frozen=True)
class NativeMcpSpec(NativeStdioSpec):
    directory_name: str = "mcp-sandboxes"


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
