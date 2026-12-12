"""Load native adapters off the event loop before creating a connection on its owner loop."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

import httpx2

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import McpConnectionConfig
from zeekagent.modules.capabilities.mcp.api.container_mcp import ContainerMcpSpec
from zeekagent.modules.contracts.api.credentials import CredentialReader

if TYPE_CHECKING:
    from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_session import McpSession


def _session_type() -> type[McpSession]:
    from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_session import McpSession

    return McpSession


async def prepare_session(
    definition: McpConnectionConfig,
    credentials: CredentialReader,
    workspace_id: str | None,
    authorize: Callable[[], Awaitable[None]],
    *,
    transport: httpx2.AsyncBaseTransport | None,
    timeout_seconds: float,
    max_response_bytes: int,
    oauth: httpx2.Auth | None = None,
    container_spec: ContainerMcpSpec | None = None,
    catalog_changed: Callable[[list[dict[str, Any]]], Awaitable[None]] | None = None,
    disconnected: Callable[[], Awaitable[None]] | None = None,
) -> McpSession:
    try:
        session_type = await asyncio.to_thread(_session_type)
        from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_transports import (
            native_client,
        )
    except ImportError as exc:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The MCP adapter is unavailable.", 503
        ) from exc

    session: McpSession | None = None

    def notify() -> None:
        if session is not None:
            session.notify_catalog_changed()

    client = await native_client(
        definition,
        credentials,
        workspace_id,
        authorize,
        transport=transport,
        timeout_seconds=timeout_seconds,
        max_response_bytes=max_response_bytes,
        oauth=oauth,
        container_spec=container_spec,
        on_tools_changed=notify if catalog_changed else None,
    )
    session = session_type(client, catalog_changed=catalog_changed, disconnected=disconnected)
    return session
