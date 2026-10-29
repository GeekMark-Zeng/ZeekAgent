"""Build explicit native MCP transports with live credentials and request policy checks."""

import os
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx2
from fastmcp.client import Client
from fastmcp.client.transports import SSETransport, StdioTransport, StreamableHttpTransport

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import ENV_REFERENCE, HttpConnectionConfig, McpConnectionConfig
from zeekagent.modules.capabilities.mcp.internal.integrations.container_mcp import ContainerMcpSpec
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_notifications import (
    CatalogNotifications,
)
from zeekagent.modules.capabilities.mcp.internal.integrations.mcp_rounds import ManagedMcpClient
from zeekagent.modules.capabilities.mcp.internal.integrations.oauth_http import OAuthTransport
from zeekagent.modules.contracts.api.credentials import CredentialReader, CredentialReadView

Authorize = Callable[[], Awaitable[None]]


def environment_value(value: str) -> str:
    def replace(match: Any) -> str:
        name = match.group(1) or match.group(2)
        resolved = os.environ.get(name)
        if resolved is None:
            raise ServiceError(
                ErrorCode.ENV_MISSING,
                "An MCP environment reference is unavailable.",
                503,
                details={"env_var": name},
            )
        return resolved

    return ENV_REFERENCE.sub(replace, value)


def origin(value: str) -> tuple[str, str, int]:
    parsed = urlsplit(value)
    return (
        parsed.scheme.lower(),
        (parsed.hostname or "").lower(),
        parsed.port or (443 if parsed.scheme == "https" else 80),
    )


class McpRequestAuth(httpx2.Auth):
    def __init__(
        self,
        definition: HttpConnectionConfig,
        credentials: CredentialReader,
        workspace_id: str | None,
        authorize: Authorize,
        oauth: httpx2.Auth | None = None,
    ):
        self.definition, self.credentials = definition, CredentialReadView(credentials.resolve)
        self.workspace_id, self.authorize = workspace_id, authorize
        self.oauth = oauth

    async def resolve_headers(self, url: str) -> dict[str, str]:
        await self.authorize()
        if origin(url) != origin(self.definition.url):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The MCP request moved outside its approved origin.",
                403,
            )
        headers = {}
        for name, value in self.definition.headers.items():
            if name.lower() in {
                "host",
                "content-length",
                "transfer-encoding",
                "mcp-session-id",
                "mcp-protocol-version",
            }:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "MCP transport routing and protocol headers cannot be overridden.",
                    403,
                )
            resolved = environment_value(value)
            if any(character in resolved for character in "\r\n\x00"):
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE,
                    "An MCP header reference contains invalid characters.",
                    503,
                )
            headers[name] = resolved
        if self.definition.auth.type == "bearer":
            secret = await self.credentials.resolve(
                self.definition.auth.credential_ref,
                kind="mcp_token",
                workspace_id=self.workspace_id,
            )
            if not isinstance(secret, str) or any(character in secret for character in "\r\n\x00"):
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE, "The MCP bearer credential is invalid.", 503
                )
            headers["Authorization"] = "Bearer " + secret
        return headers

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        request.headers.update(await self.resolve_headers(str(request.url)))
        if self.oauth is None:
            yield request
            return
        async with aclosing(self.oauth.async_auth_flow(request)) as flow:
            outgoing = await anext(flow)
            while True:
                response = yield outgoing
                try:
                    outgoing = await flow.asend(response)
                except StopAsyncIteration:
                    return


async def native_client(
    definition: McpConnectionConfig,
    credentials: CredentialReader,
    workspace_id: str | None,
    authorize: Authorize,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
    timeout_seconds: float = 120,
    oauth: httpx2.Auth | None = None,
    max_response_bytes: int = 16 * 1024 * 1024,
    on_tools_changed: Callable[[], None] | None = None,
    container_spec: ContainerMcpSpec | None = None,
) -> Client[Any]:
    if timeout_seconds <= 0:
        raise ValueError("An MCP timeout must be positive.")
    await authorize()
    if definition.transport == "stdio":
        if definition.execution_mode != "trusted_local":
            if container_spec is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "Isolated MCP startup requires the managed container transport.",
                    503,
                )
            from zeekagent.modules.capabilities.mcp.internal.integrations.container_mcp import (
                ContainerMcpChannel,
                ContainerMcpTransport,
            )

            environment = {name: environment_value(value) for name, value in definition.env.items()}
            if any("\0" in value for value in environment.values()):
                raise ServiceError(
                    ErrorCode.ENV_MISSING, "An MCP environment value contains NUL.", 503
                )
            return ManagedMcpClient(
                ContainerMcpTransport(
                    ContainerMcpChannel(
                        container_spec,
                        [definition.command, *definition.args],
                        environment,
                        max_response_bytes,
                        write_timeout=timeout_seconds,
                    ),
                    authorize,
                ),
                timeout=timeout_seconds,
                message_handler=CatalogNotifications(on_tools_changed)
                if on_tools_changed
                else None,
            )
        target = StdioTransport(
            definition.command,
            definition.args,
            env={name: environment_value(value) for name, value in definition.env.items()},
            cwd=definition.cwd,
            keep_alive=False,
            log_file=Path(os.devnull),
        )
        return ManagedMcpClient(
            target,
            timeout=timeout_seconds,
            message_handler=CatalogNotifications(on_tools_changed) if on_tools_changed else None,
        )
    if definition.auth.type == "oauth2" and oauth is None:
        raise ServiceError(
            ErrorCode.CREDENTIAL_UNAVAILABLE,
            "MCP OAuth requires a managed authorization session.",
            503,
        )
    dynamic_auth = McpRequestAuth(definition, credentials, workspace_id, authorize, oauth)
    await dynamic_auth.resolve_headers(definition.url)

    def factory(
        headers: dict[str, str] | None = None,
        timeout: httpx2.Timeout | None = None,
        auth: httpx2.Auth | None = None,
        **options: Any,
    ) -> httpx2.AsyncClient:
        options.update(
            auth=dynamic_auth,
            headers=headers,
            follow_redirects=False,
            trust_env=False,
            timeout=timeout or httpx2.Timeout(timeout_seconds),
        )
        if oauth is not None:
            options["transport"] = OAuthTransport(transport, max_response_bytes, definition.url)
        elif transport is not None:
            options["transport"] = transport
        return httpx2.AsyncClient(**options)

    remote = (
        StreamableHttpTransport(definition.url, auth=dynamic_auth, httpx_client_factory=factory)
        if definition.transport == "streamable_http"
        else SSETransport(definition.url, auth=dynamic_auth, httpx_client_factory=factory)
    )
    return ManagedMcpClient(
        remote,
        timeout=timeout_seconds,
        message_handler=CatalogNotifications(on_tools_changed) if on_tools_changed else None,
    )
