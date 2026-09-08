"""Own a native MCP adapter in one task while preserving each caller's graph context."""

import asyncio
import contextvars
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, cast

from fastmcp.client import Client
from fastmcp.client.group import ClientGroup
from langchain.mcp import MCPAdapter, as_langchain_tool
from langchain.mcp.adapter import MCPAdapterTarget
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from pydantic import BaseModel

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.runtime.cleanup import complete_cleanup


@dataclass
class PendingCall:
    name: str
    arguments: dict[str, Any]
    call_id: str
    context: contextvars.Context
    result: asyncio.Future[ToolMessage]
    task: asyncio.Task[ToolMessage] | None = None


async def settle(awaitable: Awaitable[Any]) -> None:
    await asyncio.gather(awaitable, return_exceptions=True)


def input_schema(tool: BaseTool) -> dict[str, Any]:
    if isinstance(tool.args_schema, dict):
        return tool.args_schema
    schema = tool.get_input_schema()
    return schema.model_json_schema() if issubclass(schema, BaseModel) else schema.schema()


class McpSession:
    """Serialize calls on a held connection; closing and cancellation never reconnect implicitly."""

    def __init__(self, target: MCPAdapterTarget, *, max_pending: int = 100, max_tools: int = 1000):
        if isinstance(target, ClientGroup):
            raise ValueError("Create one owned MCP session per server instead of a client group.")
        if max_pending < 1 or max_tools < 1:
            raise ValueError("MCP session limits must be positive.")
        self.target, self.max_tools = target, max_tools
        self.queue: asyncio.Queue[PendingCall | None] = asyncio.Queue(maxsize=max_pending)
        self.owner: asyncio.Task[None] | None = None
        self.ready: asyncio.Future[None] | None = None
        self.active: PendingCall | None = None
        self.tools: dict[str, BaseTool] = {}
        self.output_schemas: dict[str, dict[str, Any] | None] = {}
        self.protocol_version: str | None = None
        self.closing = False

    @staticmethod
    def closed() -> ServiceError:
        return ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The MCP connection is closed.", 409)

    async def start(self) -> None:
        if self.closing:
            raise self.closed()
        if self.owner is None:
            self.ready = asyncio.get_running_loop().create_future()
            self.ready.add_done_callback(
                lambda value: None if value.cancelled() else value.exception()
            )
            self.owner = asyncio.create_task(self.serve(), name="zeek-mcp-session")
        assert self.ready is not None
        await asyncio.shield(self.ready)

    def catalog(self) -> list[dict[str, Any]]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": input_schema(tool),
                "output_schema": self.output_schemas.get(tool.name),
                "metadata": tool.metadata or {},
            }
            for tool in self.tools.values()
        ]

    async def invoke(self, name: str, arguments: dict[str, Any], call_id: str) -> ToolMessage:
        await self.start()
        if self.closing or self.owner is None or self.owner.done():
            raise self.closed()
        result: asyncio.Future[ToolMessage] = asyncio.get_running_loop().create_future()
        call = PendingCall(name, arguments, call_id, contextvars.copy_context(), result)
        try:
            self.queue.put_nowait(call)
        except asyncio.QueueFull:
            raise ServiceError(
                ErrorCode.CAPACITY_EXCEEDED, "The MCP connection queue is full.", 429
            ) from None
        try:
            return await result
        except asyncio.CancelledError:
            result.cancel()
            if call.task is not None:
                call.task.cancel()
                await complete_cleanup(settle(call.task))
            raise

    async def execute(self, call: PendingCall) -> ToolMessage:
        tool = self.tools.get(call.name)
        if tool is None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "The MCP tool is not in this catalog.", 404
            )
        value = await tool.ainvoke(
            {"name": call.name, "args": call.arguments, "id": call.call_id, "type": "tool_call"}
        )
        if not isinstance(value, ToolMessage):
            raise ServiceError(
                ErrorCode.INTERNAL_ERROR, "The MCP adapter returned an invalid tool result.", 500
            )
        return value

    async def serve(self) -> None:
        assert self.ready is not None
        adapter: MCPAdapter | None = None
        failure: BaseException | None = None
        try:
            adapter = MCPAdapter(self.target)
            async with adapter:
                if isinstance(adapter.client, Client):
                    self.protocol_version = adapter.client.protocol_version
                remote = await adapter.client.list_tools(cache_mode="use")
                discovered = [await as_langchain_tool(tool, adapter.client) for tool in remote]
                self.output_schemas = {tool.name: tool.output_schema for tool in remote}
                if len(discovered) > self.max_tools or len(
                    {tool.name for tool in discovered}
                ) != len(discovered):
                    raise ServiceError(
                        ErrorCode.CAPACITY_EXCEEDED,
                        "The MCP tool catalog is oversized or contains duplicate names.",
                        413,
                    )
                self.tools = {tool.name: tool for tool in discovered}
                if (
                    len(json.dumps(self.catalog(), ensure_ascii=False, allow_nan=False).encode())
                    > 4 * 1024 * 1024
                ):
                    raise ServiceError(
                        ErrorCode.CAPACITY_EXCEEDED, "The MCP catalog exceeds its byte limit.", 413
                    )
                self.ready.set_result(None)
                while not self.closing:
                    call = await self.queue.get()
                    if call is None:
                        break
                    if call.result.cancelled():
                        continue
                    self.active = call
                    call.task = asyncio.create_task(self.execute(call), context=call.context)
                    try:
                        value = await call.task
                    except BaseException as error:
                        if not call.result.done():
                            if isinstance(error, asyncio.CancelledError):
                                call.result.cancel()
                            else:
                                call.result.set_exception(error)
                    else:
                        if not call.result.done():
                            call.result.set_result(value)
                    finally:
                        self.active = None
        except BaseException as error:
            failure = error
            if not self.ready.done():
                self.ready.set_exception(error)
        finally:
            self.closing = True
            self.reject_pending()
            if adapter is not None and isinstance(adapter.client, Client):
                try:
                    await cast(Callable[[], Awaitable[None]], adapter.client.close)()
                except Exception:
                    await adapter.client.transport.close()
                    if failure is None:
                        raise

    def reject_pending(self) -> None:
        while not self.queue.empty():
            call = self.queue.get_nowait()
            if call is not None and not call.result.done():
                call.result.set_exception(self.closed())

    async def close(self) -> None:
        self.closing = True
        self.reject_pending()
        if self.active is not None and self.active.task is not None:
            self.active.task.cancel()
        if self.owner is not None and not self.owner.done():
            if self.ready is not None and not self.ready.done():
                self.ready.set_exception(self.closed())
                self.owner.cancel()
            else:
                self.queue.put_nowait(None)
            await complete_cleanup(settle(self.owner))
        if self.owner is not None and self.owner.done() and not self.owner.cancelled():
            self.owner.result()

    async def __aenter__(self) -> "McpSession":
        try:
            await self.start()
        except BaseException:
            await self.close()
            raise
        return self

    async def __aexit__(self, *exceptions: Any) -> None:
        await self.close()
