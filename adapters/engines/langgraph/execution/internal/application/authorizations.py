"""Own explicit native OAuth transactions independently of HTTP callback lifetimes."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import httpx2
from pydantic import AnyHttpUrl
from sqlalchemy import func, insert, or_, select

from zeekagent.adapters.engines.runtime.execution.internal.application.credentials import (
    CredentialService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.mcp_servers import (
    McpServerService,
)
from zeekagent.adapters.mcp.api.oauth_runtime import RefreshingOAuth
from zeekagent.adapters.mcp.api.session_factory import prepare_session
from zeekagent.adapters.storage.api.conversation_tables import sessions
from zeekagent.adapters.storage.api.oauth_tables import authorizations
from zeekagent.adapters.storage.api.transactions import MutationResult, Transaction
from zeekagent.domain.authorizations import Authorization, AuthorizationCreate, OAuthCallbackResult
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.mcp import McpServer, http_endpoint
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import content_digest, new_id, utc_now

if TYPE_CHECKING:
    from mcp.shared.auth import AuthorizationCodeResult

    from zeekagent.adapters.engines.runtime.execution.internal.integrations.oauth_storage import (
        NativeOAuthStorage,
    )


def _storage_type() -> type[NativeOAuthStorage]:
    try:
        from .....runtime.execution.internal.integrations.oauth_storage import (
            NativeOAuthStorage,
        )
    except ImportError as exc:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The MCP OAuth adapter is unavailable.", 503
        ) from exc
    return NativeOAuthStorage


class AuthorizationDenied(Exception):
    pass


@dataclass
class PendingAuthorization:
    callback: asyncio.Future[AuthorizationCodeResult]
    task: asyncio.Task[None] | None = None


async def row(transaction: Transaction, identifier: str) -> Any:
    value = (
        (
            await transaction.connection.execute(
                select(authorizations).where(authorizations.c.id == identifier)
            )
        )
        .mappings()
        .one_or_none()
    )
    if value is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "Authorization transaction not found.", 404
        )
    return value


async def save(
    transaction: Transaction,
    current: Authorization,
    *,
    fields: dict[str, Any] | None = None,
    **changes: Any,
) -> Authorization:
    updated = current.model_copy(
        update={**changes, "version": current.version + 1, "updated_at": utc_now()}
    )
    await transaction.update_versioned(
        authorizations,
        current.id,
        current.version,
        {
            "updated_at": updated.updated_at.isoformat(),
            "status": updated.status,
            "snapshot_json": updated.model_dump(mode="json"),
            **(fields or {}),
        },
    )
    await transaction.append_event(
        EventDraft(
            type="mcp.status",
            payload={
                "server_id": updated.server_id,
                "authorization_id": updated.id,
                "status": updated.status,
                "version": updated.version,
                "diagnostics": [item.model_dump(mode="json") for item in updated.diagnostics],
            },
        )
    )
    return updated


class AuthorizationService:
    def __init__(
        self,
        servers: McpServerService,
        credentials: CredentialService,
        transport: httpx2.AsyncBaseTransport | None = None,
        *,
        ttl_seconds: int | None = None,
    ):
        self.servers, self.credentials, self.transport = servers, credentials, transport
        self.database, self.settings = servers.database, servers.settings
        self.ttl_seconds = ttl_seconds or self.settings.oauth.authorization_ttl_seconds
        self.pending: dict[str, PendingAuthorization] = {}
        self.storage_locks: dict[str, asyncio.Lock] = {}
        self._oauth_type: type[NativeOAuthStorage] | None = None
        self.flow_locks: dict[str, asyncio.Lock] = {}

    async def _storage(
        self, server: McpServer, *, fresh_key: str | None = None
    ) -> NativeOAuthStorage:
        if self._oauth_type is None:
            self._oauth_type = await asyncio.to_thread(_storage_type)
        return self.storage(server, fresh_key=fresh_key)

    def storage(self, server: McpServer, *, fresh_key: str | None = None) -> NativeOAuthStorage:
        storage_type = self._oauth_type or _storage_type()
        return storage_type(
            self.credentials,
            server,
            self.storage_locks.setdefault(server.id, asyncio.Lock()),
            fresh_key=fresh_key,
        )

    def callback_url(self, server_id: str) -> tuple[str, str]:
        alias = "oauth_callback_" + content_digest(server_id)[7:39]
        host = self.settings.host
        if ":" in host:
            host = "[" + host + "]"
        return alias, f"http://{host}:{self.settings.port}/api/v1/authorizations/{alias}/callback"

    async def authorize_source(self, server: McpServer) -> None:
        current = await self.servers.get(server.id)
        if not current.enabled or current.connection != server.connection:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The MCP authorization source changed or was disabled.",
                403,
            )

    async def server_status(self, server: McpServer) -> McpServer:
        definition = server.connection
        if definition.transport == "stdio" or definition.auth.type == "none":
            return server
        status: Literal["required", "pending", "authorized", "failed"] = "required"
        diagnostics = list(server.diagnostics)
        try:
            if definition.auth.type == "bearer":
                await self.credentials.resolve(
                    definition.auth.credential_ref,
                    kind="mcp_token",
                    workspace_id=server.source.scope_id,
                )
                status = "authorized"
            else:
                async with self.database.engine.connect() as connection:
                    pending = await connection.scalar(
                        select(authorizations.c.id).where(
                            authorizations.c.server_id == server.id,
                            authorizations.c.status == "pending",
                        )
                    )
                token = None
                if not pending:
                    storage = await self._storage(server)
                    token = await storage.get_tokens()
                usable = token is not None and (
                    token.expires_in is None
                    or token.expires_in > 0
                    or token.refresh_token is not None
                )
                status = "pending" if pending else "authorized" if usable else "required"
        except ServiceError as error:
            diagnostics.append(
                Diagnostic(code=error.code.value, severity="warning", message=error.message)
            )
        return server.model_copy(
            update={"authorization_status": status, "diagnostics": diagnostics}
        )

    async def client_auth(
        self, server: McpServer, authorize: Callable[[], Awaitable[None]]
    ) -> httpx2.Auth:
        definition = server.connection
        if definition.transport == "stdio" or definition.auth.type != "oauth2":
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE, "This server does not use HTTP OAuth.", 503
            )
        storage = await self._storage(server)
        from mcp.shared.auth import OAuthClientMetadata

        from zeekagent.adapters.mcp.api.oauth_http import GuardedOAuth
        from zeekagent.adapters.mcp.api.oauth_provider import native_oauth_provider

        _, callback_url = self.callback_url(server.id)
        configured_token_url = definition.auth.token_url

        async def gate() -> None:
            await authorize()
            await self.authorize_source(server)
            async with self.database.engine.connect() as connection:
                pending = await connection.scalar(
                    select(authorizations.c.id).where(
                        authorizations.c.server_id == server.id,
                        authorizations.c.status == "pending",
                    )
                )
            if pending:
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE,
                    "Complete the pending OAuth transaction before connecting.",
                    503,
                    details={"authorization_id": pending},
                )
            if await storage.get_tokens() is None:
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE,
                    "Start an OAuth authorization transaction for this MCP server.",
                    503,
                )

        async def prepare() -> httpx2.Auth:
            await gate()
            tokens = await storage.get_tokens()
            info = await storage.get_client_info()
            saved = await storage.get_metadata()
            if (
                info
                and info.issuer
                and saved
                and info.issuer.rstrip("/") != str(saved.issuer).rstrip("/")
            ):
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE,
                    "The OAuth issuer binding requires authorization again.",
                    503,
                )
            if (
                tokens
                and tokens.expires_in is not None
                and tokens.expires_in <= 0
                and tokens.refresh_token
                and ((saved is None and not configured_token_url) or info is None)
            ):
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE,
                    "OAuth refresh metadata is unavailable; authorize again.",
                    503,
                )

            async def requires_browser(url: str) -> None:
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE,
                    "This MCP server requires a new explicit OAuth authorization transaction.",
                    503,
                )

            assert definition.auth.type == "oauth2"
            metadata = OAuthClientMetadata(
                client_name="ZeekAgent",
                redirect_uris=[AnyHttpUrl(callback_url)],
                scope=" ".join(definition.auth.scopes),
                token_endpoint_auth_method="none",
            )
            provider = await native_oauth_provider(
                definition.url, metadata, storage, redirect=requires_browser, server_metadata=saved
            )
            return GuardedOAuth(provider, definition, storage, gate)

        await prepare()
        return RefreshingOAuth(self.flow_locks.setdefault(server.id, asyncio.Lock()), prepare)

    async def create(
        self, server_id: str, request: AuthorizationCreate, key: str
    ) -> MutationResult:
        path = f"/api/v1/mcp-servers/{server_id}/authorizations"
        body = request.model_dump(mode="json")
        previous = await self.database.replay("POST", path, key, body)
        if previous is not None:
            return previous
        server = await self.servers.get(server_id)
        if (
            not server.enabled
            or server.connection.transport == "stdio"
            or server.connection.auth.type != "oauth2"
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Enable an HTTP MCP server configured for OAuth first.",
                409,
            )
        await self.credentials.ensure_encryption()
        alias, callback_url = self.callback_url(server.id)
        async with self.database.engine.connect() as connection:
            pending_ids = list(
                await connection.scalars(
                    select(authorizations.c.id).where(authorizations.c.status == "pending")
                )
            )
        for identifier in pending_ids:
            await self.get(identifier)

        async def accept(transaction: Transaction) -> MutationResult:
            if request.session_id is not None:
                session = (
                    (
                        await transaction.connection.execute(
                            select(sessions).where(sessions.c.id == request.session_id)
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
                if session is None:
                    raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
                if server.source.scope_id not in {None, session["workspace_id"]}:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "This MCP server is outside the session workspace.",
                        403,
                    )
            pending = await transaction.connection.scalar(
                select(authorizations.c.id).where(
                    authorizations.c.server_id == server.id, authorizations.c.status == "pending"
                )
            )
            if pending:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "An authorization is already pending for this server.",
                    409,
                    details={"authorization_id": pending},
                )
            count = await transaction.connection.scalar(
                select(func.count())
                .select_from(authorizations)
                .where(authorizations.c.status == "pending")
            )
            if count is not None and count >= self.settings.oauth.pending_authorizations:
                raise ServiceError(
                    ErrorCode.CAPACITY_EXCEEDED,
                    "The pending OAuth transaction limit has been reached.",
                    429,
                )
            now = utc_now()
            value = Authorization(
                id=new_id("authorization"),
                created_at=now,
                updated_at=now,
                server_id=server.id,
                expires_at=now + timedelta(seconds=self.ttl_seconds),
                callback_url=callback_url,
            )
            payload = {"server": server.model_dump(mode="json"), "scopes": request.scopes}
            await transaction.connection.execute(
                insert(authorizations).values(
                    id=value.id,
                    version=1,
                    created_at=now.isoformat(),
                    updated_at=now.isoformat(),
                    server_id=server.id,
                    callback_alias=alias,
                    callback_used=False,
                    status="pending",
                    payload_json=payload,
                    snapshot_json=value.model_dump(mode="json"),
                )
            )
            return MutationResult(
                status_code=201,
                body=value.model_dump(mode="json"),
                headers={"Location": f"/api/v1/authorizations/{value.id}", "ETag": '"1"'},
            )

        result = await self.database.mutate("POST", path, key, body, accept)
        identifier = str(result.body["id"])
        if identifier not in self.pending:
            entry = PendingAuthorization(asyncio.get_running_loop().create_future())
            self.pending[identifier] = entry
            entry.task = asyncio.create_task(
                self.execute(identifier, entry), name="zeek-oauth-" + identifier
            )
        return result

    async def get(self, identifier: str) -> Authorization:
        expired = False
        async with self.database.transaction() as transaction:
            record = await row(transaction, identifier)
            value = Authorization.model_validate(record["snapshot_json"])
            if (
                value.status == "pending"
                and not record["callback_used"]
                and value.expires_at <= utc_now()
            ):
                value = await save(transaction, value, status="expired")
                expired = True
        if expired and (entry := self.pending.get(identifier)) and entry.task:
            entry.task.cancel()
        return value

    async def finish(
        self,
        identifier: str,
        status: Literal["authorized", "denied", "failed", "expired"],
        *,
        credential_ref: str | None = None,
    ) -> None:
        async with self.database.transaction() as transaction:
            current = Authorization.model_validate(
                (await row(transaction, identifier))["snapshot_json"]
            )
            if current.status != "pending":
                return
            await save(
                transaction,
                current,
                status=status,
                credential_ref=credential_ref,
                diagnostics=[]
                if status == "authorized"
                else [
                    Diagnostic(
                        code="oauth_" + status,
                        severity="warning",
                        message="Authorization did not complete; start a new transaction.",
                    )
                ],
            )

    async def execute(self, identifier: str, entry: PendingAuthorization) -> None:
        value: Authorization | None = None
        try:
            async with self.database.transaction() as transaction:
                record = await row(transaction, identifier)
                value = Authorization.model_validate(record["snapshot_json"])
                payload = record["payload_json"]
            server = McpServer.model_validate(payload["server"])
            definition = server.connection
            assert definition.transport != "stdio" and definition.auth.type == "oauth2"
            storage = await self._storage(server, fresh_key=identifier)
            from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata

            from zeekagent.adapters.mcp.api.oauth_http import (
                GuardedOAuth,
                require_secure_endpoint,
            )
            from zeekagent.adapters.mcp.api.oauth_provider import native_oauth_provider

            scopes = list(dict.fromkeys([*definition.auth.scopes, *payload["scopes"]]))
            expected_authorization_url = definition.auth.authorization_url
            metadata = OAuthClientMetadata(
                client_name="ZeekAgent",
                redirect_uris=[AnyHttpUrl(value.callback_url)],
                grant_types=["authorization_code", "refresh_token"],
                response_types=["code"],
                scope=" ".join(scopes),
                token_endpoint_auth_method="none",
            )
            if definition.auth.client_id:
                await storage.set_client_info(
                    OAuthClientInformationFull(
                        client_id=definition.auth.client_id, **metadata.model_dump()
                    )
                )

            async def redirect(url: str) -> None:
                await self.authorize_source(server)
                require_secure_endpoint(http_endpoint(url), definition.url)
                parsed = urlsplit(url)
                query = parse_qs(parsed.query, strict_parsing=True)
                if len(query.get("state", [])) != 1 or query.get("code_challenge_method") != [
                    "S256"
                ]:
                    raise ValueError(
                        "The native redirect requires a unique state and S256 challenge."
                    )
                expected = expected_authorization_url
                if expected:
                    configured = urlsplit(expected)
                    if provider.context.oauth_metadata is None:
                        extra = parse_qs(configured.query, strict_parsing=True)
                        if set(extra) & {
                            "client_secret",
                            "access_token",
                            "refresh_token",
                            "code",
                            "code_verifier",
                        }:
                            raise ValueError(
                                "OAuth secrets cannot be placed in authorization URLs."
                            )
                        if any(
                            key in query and query[key] != values for key, values in extra.items()
                        ):
                            raise ValueError("OAuth parameters conflict with protocol security.")
                        query.update(extra)
                        parsed = configured
                    elif httpx2.URL(expected).copy_with(query=b"") != httpx2.URL(url).copy_with(
                        query=b""
                    ):
                        raise ValueError(
                            "The OAuth authorization endpoint differs from configuration."
                        )
                    require_secure_endpoint(expected, definition.url)
                scope = " ".join(dict.fromkeys([*query.get("scope", [""])[0].split(), *scopes]))
                query["scope"] = [scope]
                provider.context.client_metadata.scope = scope
                final_url = urlunsplit(parsed._replace(query=urlencode(query, doseq=True)))
                async with self.database.transaction() as transaction:
                    record = await row(transaction, identifier)
                    current = Authorization.model_validate(record["snapshot_json"])
                    if (
                        record["callback_used"]
                        or current.status != "pending"
                        or current.expires_at <= utc_now()
                    ):
                        raise ValueError("The authorization expired before redirect.")
                    await save(
                        transaction,
                        current,
                        authorization_url=final_url,
                        fields={"state_digest": content_digest(query["state"][0])},
                    )

            async def callback() -> AuthorizationCodeResult:
                assert value is not None
                remaining = max(0.0, (value.expires_at - utc_now()).total_seconds())
                return await asyncio.wait_for(asyncio.shield(entry.callback), remaining)

            provider = await native_oauth_provider(
                definition.url,
                metadata,
                storage,
                redirect=redirect,
                callback=callback,
                server_metadata=await storage.get_metadata(),
            )
            guarded = GuardedOAuth(
                provider, definition, storage, lambda: self.authorize_source(server)
            )
            async with self.flow_locks.setdefault(server.id, asyncio.Lock()):
                actor = await prepare_session(
                    definition,
                    self.credentials,
                    server.source.scope_id,
                    lambda: self.authorize_source(server),
                    transport=self.transport,
                    timeout_seconds=self.ttl_seconds + self.settings.limits.tool_timeout_seconds,
                    oauth=guarded,
                    max_response_bytes=self.settings.max_request_bytes,
                )
                try:
                    await actor.start()
                finally:
                    await actor.close()
                reference = await storage.reference("token")
                if reference is None:
                    raise ValueError("No native OAuth token was persisted.")
                await self.authorize_source(server)
                await self.finish(identifier, "authorized", credential_ref=reference)
        except AuthorizationDenied:
            await self.finish(identifier, "denied")
        except TimeoutError:
            await self.finish(identifier, "expired")
        except asyncio.CancelledError:
            await self.finish(identifier, "failed")
        except Exception:
            denied = (
                entry.callback.done()
                and not entry.callback.cancelled()
                and isinstance(entry.callback.exception(), AuthorizationDenied)
            )
            expired = (
                value is not None and value.expires_at <= utc_now() and not entry.callback.done()
            )
            await self.finish(
                identifier, "denied" if denied else "expired" if expired else "failed"
            )
        finally:
            if not entry.callback.done():
                entry.callback.cancel()
            self.pending.pop(identifier, None)

    async def callback(
        self,
        identifier: str,
        state: str,
        code: str | None,
        error: str | None,
        issuer: str | None = None,
    ) -> OAuthCallbackResult:
        if (code is None) == (error is None) or code == "" or error == "":
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Supply exactly one nonempty OAuth code or error.", 422
            )
        async with self.database.engine.connect() as connection:
            record = (
                (
                    await connection.execute(
                        select(authorizations).where(
                            or_(
                                authorizations.c.id == identifier,
                                authorizations.c.callback_alias == identifier,
                            ),
                            authorizations.c.state_digest == content_digest(state),
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
        if record is None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The OAuth callback state does not match a transaction.",
                403,
            )
        value = await self.get(record["id"])
        if value.status == "expired":
            raise ServiceError(
                ErrorCode.PREVIEW_EXPIRED, "The authorization transaction expired.", 410
            )
        entry = self.pending.get(value.id)
        if value.status != "pending" or entry is None or entry.task is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "This authorization no longer accepts a callback.",
                409,
            )
        async with self.database.transaction() as transaction:
            current = await row(transaction, value.id)
            if (
                current["callback_used"]
                or current["status"] != "pending"
                or not secrets.compare_digest(current["state_digest"] or "", content_digest(state))
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The OAuth callback has already been consumed.",
                    409,
                )
            await save(
                transaction,
                Authorization.model_validate(current["snapshot_json"]),
                fields={"callback_used": True},
            )
        if error:
            entry.callback.set_exception(AuthorizationDenied("Authorization was denied."))
        else:
            from mcp.shared.auth import AuthorizationCodeResult

            entry.callback.set_result(
                AuthorizationCodeResult(code=code or "", state=state, iss=issuer)
            )
        await asyncio.shield(entry.task)
        final = await self.get(value.id)
        return OAuthCallbackResult(
            authorization_id=final.id,
            status="authorized"
            if final.status == "authorized"
            else "denied"
            if final.status == "denied"
            else "failed",
            message="Authorization completed."
            if final.status == "authorized"
            else "Authorization did not complete.",
        )

    async def recover(self) -> None:
        async with self.database.transaction() as transaction:
            values = list(
                await transaction.connection.scalars(
                    select(authorizations.c.snapshot_json).where(
                        authorizations.c.status == "pending"
                    )
                )
            )
            for value in values:
                await save(
                    transaction,
                    Authorization.model_validate(value),
                    status="failed",
                    diagnostics=[
                        Diagnostic(
                            code="oauth_interrupted",
                            severity="warning",
                            message="The authorization owner stopped; start a new transaction.",
                        )
                    ],
                )

    async def source_changed(self, server_id: str) -> None:
        try:
            server = await self.servers.get(server_id)
        except ServiceError as error:
            if error.status_code not in {404, 409}:
                raise
            server = None
        async with self.database.engine.connect() as connection:
            records = (
                (
                    await connection.execute(
                        select(authorizations.c.id, authorizations.c.payload_json).where(
                            authorizations.c.server_id == server_id,
                            authorizations.c.status == "pending",
                        )
                    )
                )
                .mappings()
                .all()
            )
        ids = [
            record["id"]
            for record in records
            if server is None
            or not server.enabled
            or McpServer.model_validate(record["payload_json"]["server"]).connection
            != server.connection
        ]
        tasks = []
        for identifier in ids:
            if (entry := self.pending.get(identifier)) and entry.task:
                entry.task.cancel()
                tasks.append(entry.task)
        await asyncio.gather(*tasks, return_exceptions=True)
        for identifier in ids:
            await self.finish(identifier, "failed")
            if (entry := self.pending.pop(identifier, None)) and not entry.callback.done():
                entry.callback.cancel()

    async def shutdown(self) -> None:
        tasks = [entry.task for entry in self.pending.values() if entry.task]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for entry in self.pending.values():
            if not entry.callback.done():
                entry.callback.cancel()
        self.pending.clear()
        await self.recover()
