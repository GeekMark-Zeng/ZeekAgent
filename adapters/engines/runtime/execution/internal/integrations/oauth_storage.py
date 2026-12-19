"""Implement the native MCP TokenStorage contract using scope-bound encrypted credentials."""

import asyncio
import json
import math
from datetime import timedelta
from typing import Any

from mcp.client.auth import TokenStorage
from mcp.shared.auth import OAuthClientInformationFull, OAuthMetadata, OAuthToken
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.engines.runtime.execution.internal.application.credentials import (
    CredentialService,
    secret_value,
)
from zeekagent.adapters.storage.api.oauth_tables import oauth_credentials
from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.credentials import KeyringCredentialCreate, OAuthTokenValue
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import McpServer
from zeekagent.domain.serialization import canonical_json, content_digest, utc_now


class NativeOAuthStorage(TokenStorage):
    def __init__(
        self,
        credentials: CredentialService,
        server: McpServer,
        lock: asyncio.Lock,
        *,
        fresh_key: str | None = None,
    ):
        self.credentials, self.server, self.lock = credentials, server, lock
        self.database = credentials.database
        self.fresh_key = fresh_key
        self.pending_metadata: OAuthMetadata | None = None
        self.digest = content_digest(server.connection.model_dump(mode="json"))
        self.id = "oauth_credentials_" + content_digest([server.id, self.digest])[7:]
        self.workspace_id = server.source.scope_id
        self.scope = (
            WriteScope(scope="workspace", workspace_id=self.workspace_id)
            if self.workspace_id
            else WriteScope(scope="user")
        )

    async def initialize(self) -> None:
        async with self.database.transaction() as transaction:
            await transaction.connection.execute(
                insert(oauth_credentials)
                .values(
                    id=self.id,
                    version=1,
                    server_id=self.server.id,
                    config_digest=self.digest,
                )
                .on_conflict_do_nothing(index_elements=[oauth_credentials.c.id])
            )

    async def reference(self, role: str) -> str | None:
        async with self.database.engine.connect() as connection:
            reference = await connection.scalar(
                select(oauth_credentials.c[role + "_credential_id"]).where(
                    oauth_credentials.c.id == self.id
                )
            )
        return reference

    async def _get(self, role: str) -> str | dict[str, Any] | None:
        reference = await self.reference(role)
        if reference is None:
            return None
        return await self.credentials.resolve(
            reference, kind="mcp_oauth", workspace_id=self.workspace_id
        )

    async def _set(self, role: str, value: SecretStr | OAuthTokenValue) -> None:
        async with self.lock:
            await self.initialize()
            reference = await self.reference(role)
            if reference is not None and self.fresh_key is None:
                current = await self.credentials.get(reference)
                await self.credentials.replace_secret(
                    reference,
                    value,
                    kind="mcp_oauth",
                    workspace_id=self.workspace_id,
                    version=current.version,
                )
                return
            result = await self.credentials.create(
                KeyringCredentialCreate(
                    source="system_keyring",
                    kind="mcp_oauth",
                    write_scope=self.scope,
                    label=f"MCP {self.server.name}: OAuth {role}",
                    secret=value,
                ),
                "oauth:"
                + content_digest(
                    [
                        self.id,
                        role,
                        self.fresh_key or "initial",
                        content_digest(secret_value(value)),
                    ]
                )[7:],
            )
            async with self.database.transaction() as transaction:
                row = (
                    (
                        await transaction.connection.execute(
                            select(oauth_credentials).where(oauth_credentials.c.id == self.id)
                        )
                    )
                    .mappings()
                    .one()
                )
                if row[role + "_credential_id"] is not None and self.fresh_key is None:
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT, "The OAuth credential binding changed.", 412
                    )
                await transaction.update_versioned(
                    oauth_credentials,
                    self.id,
                    row["version"],
                    {
                        role + "_credential_id": result.body["id"],
                        **(
                            {"metadata_json": self.pending_metadata.model_dump(mode="json")}
                            if role == "token" and self.pending_metadata is not None
                            else {}
                        ),
                    },
                )

    async def get_tokens(self) -> OAuthToken | None:
        if self.fresh_key is not None:
            return None
        value = await self._get("token")
        if value is None and self.server.connection.transport != "stdio":
            auth = self.server.connection.auth
            if auth.type == "oauth2" and auth.credential_ref is not None:
                value = await self.credentials.resolve(
                    auth.credential_ref, kind="mcp_oauth", workspace_id=self.workspace_id
                )
        if value is None:
            return None
        if isinstance(value, str):
            return OAuthToken(access_token=value)
        saved = OAuthTokenValue.model_validate(value)
        remaining = (
            math.floor((saved.expires_at - utc_now()).total_seconds()) if saved.expires_at else None
        )
        return OAuthToken(
            access_token=saved.access_token.get_secret_value(),
            refresh_token=saved.refresh_token.get_secret_value() if saved.refresh_token else None,
            expires_in=(remaining if remaining else -1) if remaining is not None else None,
            scope=" ".join(saved.scopes) or None,
        )

    async def set_tokens(self, tokens: OAuthToken) -> None:
        await self._set(
            "token",
            OAuthTokenValue(
                access_token=SecretStr(tokens.access_token),
                refresh_token=SecretStr(tokens.refresh_token) if tokens.refresh_token else None,
                expires_at=utc_now() + timedelta(seconds=tokens.expires_in)
                if tokens.expires_in is not None
                else None,
                scopes=tokens.scope.split() if tokens.scope else [],
            ),
        )

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        reference = await self.reference("client")
        if (
            self.fresh_key is not None
            and reference
            and (await self.credentials.get(reference)).status == "revoked"
        ):
            return None
        value = await self._get("client")
        if value is None:
            return None
        try:
            decoded = json.loads(value) if isinstance(value, str) else {}
            if (
                decoded.get("server_id") != self.server.id
                or decoded.get("config_digest") != self.digest
            ):
                raise ValueError("OAuth registration identity changed.")
            return OAuthClientInformationFull.model_validate(decoded["client_info"])
        except (ValueError, TypeError, KeyError) as error:
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE,
                "The OAuth client registration cannot be verified.",
                503,
            ) from error

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        await self._set(
            "client",
            SecretStr(
                canonical_json(
                    {
                        "server_id": self.server.id,
                        "config_digest": self.digest,
                        "client_info": client_info.model_dump(mode="json"),
                    }
                )
            ),
        )

    async def get_metadata(self) -> OAuthMetadata | None:
        async with self.database.engine.connect() as connection:
            value = await connection.scalar(
                select(oauth_credentials.c.metadata_json).where(oauth_credentials.c.id == self.id)
            )
        return OAuthMetadata.model_validate(value) if value else None

    async def set_metadata(self, metadata: OAuthMetadata) -> None:
        await self.initialize()
        async with self.database.transaction() as transaction:
            await transaction.connection.execute(
                oauth_credentials.update()
                .where(oauth_credentials.c.id == self.id)
                .values(metadata_json=metadata.model_dump(mode="json"))
            )
