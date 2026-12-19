"""Native OAuth stores preserve expiry, encryption, source scope, and explicit revocation."""

import asyncio

import httpx2
import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken
from sqlalchemy import select

from tests.persistence.test_credentials import database as database
from tests.persistence.test_credentials import service as service
from zeekagent.adapters.engines.runtime.execution.internal.application.mcp_servers import (
    McpServerService,
)
from zeekagent.adapters.engines.runtime.execution.internal.integrations.oauth_storage import (
    NativeOAuthStorage,
)
from zeekagent.adapters.mcp.internal.integrations.oauth_provider import (
    native_oauth_provider,
)
from zeekagent.adapters.storage.internal.persistence.credential_tables import credentials
from zeekagent.config import AppSettings
from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.credentials import EnvironmentCredentialCreate
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.mcp import McpServer, McpServerCreate


@pytest.fixture
async def storage(service, tmp_path):
    server = await McpServerService(service.database, AppSettings(data_dir=tmp_path)).create(
        McpServerCreate.model_validate(
            {
                "name": "oauth",
                "write_scope": {"scope": "user"},
                "connection": {
                    "transport": "streamable_http",
                    "url": "https://example.com/mcp",
                    "auth": {"type": "oauth2"},
                },
                "enabled": True,
            }
        ),
        "oauth-server",
    )
    return NativeOAuthStorage(service, McpServer.model_validate(server.body), asyncio.Lock())


async def test_native_registration_and_tokens_are_encrypted_and_reload_after_reconstruction(
    storage,
):
    client = OAuthClientInformationFull(
        client_id="native-client",
        client_secret="registration-secret",
        redirect_uris=["http://127.0.0.1/callback"],
    )
    await storage.set_client_info(client)
    await storage.set_tokens(
        OAuthToken(
            access_token="access-secret",
            refresh_token="refresh-secret",
            expires_in=3600,
            scope="read write",
        )
    )
    restored = NativeOAuthStorage(storage.credentials, storage.server, storage.lock)
    assert await restored.get_client_info() == client
    token = await restored.get_tokens()
    assert token.access_token == "access-secret" and token.refresh_token == "refresh-secret"
    assert 3500 < token.expires_in <= 3600 and token.scope == "read write"
    async with storage.database.engine.connect() as connection:
        rows = (await connection.execute(select(credentials))).mappings().all()
    assert len(rows) == 2
    assert all(isinstance(row["ciphertext"], bytes) for row in rows)
    assert all(
        secret not in repr(rows)
        for secret in ["registration-secret", "access-secret", "refresh-secret"]
    )


async def test_refresh_replaces_the_same_reference_and_revocation_prevents_further_storage(storage):
    await storage.set_tokens(
        OAuthToken(access_token="initial", refresh_token="refresh", expires_in=300)
    )
    reference = await storage.reference("token")
    before = await storage.credentials.get(reference)
    await storage.set_tokens(
        OAuthToken(access_token="rotated", refresh_token="rotated-refresh", expires_in=600)
    )
    assert await storage.reference("token") == reference
    assert (await storage.get_tokens()).access_token == "rotated"
    after = await storage.credentials.get(reference)
    assert after.version == before.version + 1
    await storage.credentials.revoke(reference, after.version)
    with pytest.raises(ServiceError):
        await storage.get_tokens()
    with pytest.raises(ServiceError):
        await storage.set_tokens(OAuthToken(access_token="must-not-resurrect"))
    assert (await storage.credentials.get(reference)).status == "revoked"


async def test_expired_stored_token_drives_native_refresh_instead_of_gaining_new_lifetime(storage):
    await storage.set_client_info(
        OAuthClientInformationFull(client_id="public-client", token_endpoint_auth_method="none")
    )
    await storage.set_tokens(
        OAuthToken(access_token="expired", refresh_token="refresh", expires_in=-60)
    )
    assert (await storage.get_tokens()).expires_in < 0
    native = await native_oauth_provider(
        "https://example.com/mcp",
        OAuthClientMetadata(redirect_uris=["http://127.0.0.1/callback"]),
        storage,
    )
    flow = native.async_auth_flow(httpx2.Request("GET", "https://example.com/mcp"))
    try:
        request = await anext(flow)
        assert request.url.path == "/token"
        assert b"grant_type=refresh_token" in request.content
        assert request.headers.get("Authorization") != "Bearer expired"
    finally:
        await flow.aclose()


async def test_changed_mcp_configuration_does_not_inherit_previous_client_or_tokens(storage):
    await storage.set_tokens(OAuthToken(access_token="bound-to-old-target"))
    changed = storage.server.model_copy(
        update={
            "connection": storage.server.connection.model_copy(
                update={"url": "https://other.example/mcp"}
            )
        }
    )
    other = NativeOAuthStorage(storage.credentials, changed, storage.lock)
    assert await other.get_tokens() is None
    assert await other.get_client_info() is None


async def test_keyring_outage_does_not_fall_back_to_memory_or_plaintext(storage):
    storage.credentials.vault.accessible = False
    with pytest.raises(ServiceError):
        await storage.set_tokens(OAuthToken(access_token="must-not-store"))
    assert await storage.reference("token") is None


async def test_explicit_environment_token_can_authenticate_without_a_keyring(storage, monkeypatch):
    monkeypatch.setenv("ZEEK_OAUTH_ENV", "environment-token")
    credential = await storage.credentials.create(
        EnvironmentCredentialCreate(
            source="env",
            kind="mcp_oauth",
            write_scope=WriteScope(scope="user"),
            env_var="ZEEK_OAUTH_ENV",
        ),
        "environment-oauth",
    )
    server = storage.server.model_copy(
        update={
            "connection": storage.server.connection.model_copy(
                update={
                    "auth": storage.server.connection.auth.model_copy(
                        update={"credential_ref": credential.body["id"]}
                    )
                }
            )
        }
    )
    storage.credentials.vault.accessible = False
    current = NativeOAuthStorage(storage.credentials, server, storage.lock)
    native = await native_oauth_provider(
        server.connection.url,
        OAuthClientMetadata(redirect_uris=["http://127.0.0.1/callback"]),
        current,
    )
    flow = native.async_auth_flow(httpx2.Request("GET", server.connection.url))
    try:
        request = await anext(flow)
        assert request.headers["authorization"] == "Bearer environment-token"
    finally:
        await flow.aclose()
