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
from langchain_core.tools import BaseTool, ToolException
from pydantic import BaseModel, JsonValue

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_notifications import watch_catalog
from zeekagent.modules.contracts.api.cleanup import complete_cleanup


def preserve_transport_errors(tool: BaseTool) -> None:
    # LangChain 1.6 wraps both server replies and missing replies as ToolException.
    # Only the former can settle an operation. Propagate the transport cause so the
    # receipt and recovery layers can distinguish a lost response from a tool error.
    handler = tool.handle_tool_error
    if not callable(handler):
        raise RuntimeError("Unsupported MCP tool error handler.")

    def handle(error: ToolException) -> Any:
        if isinstance(error.__cause__, Exception):
            raise error.__cause__
        return handler(error)

    tool.handle_tool_error = handle


@dataclass
class PendingCall:
    name: str
    arguments: dict[str, Any]
    call_id: str
    context: contextvars.Context
    result: asyncio.Future[ToolMessage]
    catalog_digest: str
    task: asyncio.Task[ToolMessage] | None = None


@dataclass(frozen=True)
class RefreshCatalog:
    pass


async def settle(awaitable: Awaitable[Any]) -> None:
    await asyncio.gather(awaitable, return_exceptions=True)


def input_schema(tool: BaseTool) -> dict[str, Any]:
    if isinstance(tool.args_schema, dict):
        return tool.args_schema
    schema = tool.get_input_schema()
    return schema.model_json_schema() if issubclass(schema, BaseModel) else schema.schema()


class McpSession:
    """Serialize calls on a held connection; closing and cancellation never reconnect implicitly."""

    def __init__(
        self,
        target: MCPAdapterTarget,
        *,
        max_pending: int = 100,
        max_tools: int = 1000,
        catalog_changed: Callable[[list[dict[str, Any]]], Awaitable[None]] | None = None,
        disconnected: Callable[[], Awaitable[None]] | None = None,
    ):
        if isinstance(target, ClientGroup):
            raise ValueError("Create one owned MCP session per server instead of a client group.")
        if max_pending < 1 or max_tools < 1:
            raise ValueError("MCP session limits must be positive.")
        self.target, self.max_tools = target, max_tools
        self.queue: asyncio.Queue[PendingCall | RefreshCatalog | None] = asyncio.Queue(
            maxsize=max_pending
        )
        self.owner: asyncio.Task[None] | None = None
        self.ready: asyncio.Future[None] | None = None
        self.active: PendingCall | None = None
        self.tools: dict[str, BaseTool] = {}
        self.output_schemas: dict[str, dict[str, Any] | None] = {}
        self.protocol_version: str | None = None
        self.closing = False
        self.catalog_changed = catalog_changed
        self.disconnected = disconnected
        self.refresh_pending = False
        self.catalog_digest = ""

    def notify_catalog_changed(self) -> None:
        if self.closing or self.refresh_pending:
            return
        self.refresh_pending = True
        try:
            self.queue.put_nowait(RefreshCatalog())
        except asyncio.QueueFull:
            # The next queued call also checks this flag before dispatch.
            pass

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
        call = PendingCall(
            name, arguments, call_id, contextvars.copy_context(), result, self.catalog_digest
        )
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
        if call.catalog_digest != self.catalog_digest:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The MCP catalog changed while this call was queued.",
                403,
            )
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
        watcher: asyncio.Task[None] | None = None
        failure: BaseException | None = None
        try:
            adapter = MCPAdapter(self.target)
            async with adapter:
                if isinstance(adapter.client, Client):
                    self.protocol_version = adapter.client.protocol_version
                    capabilities = adapter.client.server_capabilities
                    if (
                        self.protocol_version == "2026-07-28"
                        and capabilities is not None
                        and capabilities.tools is not None
                        and capabilities.tools.list_changed
                    ):
                        ready = asyncio.get_running_loop().create_future()
                        watcher = asyncio.create_task(
                            watch_catalog(
                                adapter.client,
                                self.notify_catalog_changed,
                                ready,
                            )
                        )
                        watcher.add_done_callback(lambda _: self.notify_catalog_changed())
                        await ready
                await self.refresh_catalog(adapter, initial=True)
                self.ready.set_result(None)
                while not self.closing:
                    call = await self.queue.get()
                    if call is None:
                        break
                    if self.refresh_pending:
                        self.refresh_pending = False
                        try:
                            if watcher is not None and watcher.done():
                                await watcher
                                raise ServiceError(
                                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                                    "The MCP catalog subscription ended; reconnect.",
                                    503,
                                )
                            await self.refresh_catalog(adapter)
                        except BaseException as error:
                            if isinstance(call, PendingCall) and not call.result.done():
                                call.result.set_exception(error)
                            raise
                    if isinstance(call, RefreshCatalog):
                        continue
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
            unexpected = failure is not None and not self.closing
            self.closing = True
            self.reject_pending()
            if watcher is not None:
                watcher.cancel()
                await settle(watcher)
            try:
                if unexpected and self.disconnected is not None:
                    await self.disconnected()
            finally:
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
            if isinstance(call, PendingCall) and not call.result.done():
                call.result.set_exception(self.closed())

    async def refresh_catalog(self, adapter: MCPAdapter, *, initial: bool = False) -> None:
        remote = await adapter.client.list_tools(cache_mode="refresh")
        if len(remote) > self.max_tools or len({tool.name for tool in remote}) != len(remote):
            raise ServiceError(
                ErrorCode.CAPACITY_EXCEEDED,
                "The MCP tool catalog is oversized or contains duplicate names.",
                413,
            )
        discovered = [await as_langchain_tool(tool, adapter.client) for tool in remote]
        for tool in discovered:
            preserve_transport_errors(tool)
        outputs = {tool.name: tool.output_schema for tool in remote}
        catalog: list[dict[str, Any]] = [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": input_schema(tool),
                "output_schema": outputs.get(tool.name),
                "metadata": tool.metadata or {},
            }
            for tool in discovered
        ]
        if len(json.dumps(catalog, ensure_ascii=False, allow_nan=False).encode()) > 4 * 1024 * 1024:
            raise ServiceError(
                ErrorCode.CAPACITY_EXCEEDED, "The MCP catalog exceeds its byte limit.", 413
            )
        ordered = sorted(catalog, key=lambda item: item["name"])
        digest = content_digest(cast(JsonValue, ordered))
        if digest != self.catalog_digest and not initial and self.catalog_changed is not None:
            await self.catalog_changed(catalog)
        self.tools = {tool.name: tool for tool in discovered}
        self.output_schemas = outputs
        self.catalog_digest = digest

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
