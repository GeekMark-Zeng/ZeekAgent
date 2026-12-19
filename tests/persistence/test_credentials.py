"""Secrets are scope-bound encrypted payloads or live environment references."""

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select, update

from tests.api.contracts import assert_design_schema
from zeekagent.adapters.engines.runtime.execution.internal.application.credentials import (
    CredentialService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.persistence import tables as tables
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.adapters.storage.internal.persistence.credential_tables import credentials
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.config import AppSettings
from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.credentials import EnvironmentCredentialCreate, KeyringCredentialCreate
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import WorkspaceCreate
from zeekagent.security.keyring import SystemKeyVault, unavailable


class MemoryVault:
    def __init__(self):
        self.keys = {}
        self.creations = 0
        self.accessible = True

    async def read(self, key_id):
        if not self.accessible:
            raise unavailable()
        return self.keys.get(key_id)

    async def create(self, key_id):
        self.creations += 1
        self.keys[key_id] = Fernet.generate_key()
        return self.keys[key_id]


@pytest.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    assert connections.business is not None
    try:
        yield connections.business
    finally:
        await connections.close()


@pytest.fixture
def service(database):
    return CredentialService(database, MemoryVault())


def key_request(value="test-provider-secret-value"):
    return KeyringCredentialCreate(
        source="system_keyring",
        kind="provider_api_key",
        write_scope=WriteScope(scope="user"),
        secret=SecretStr(value),
    )


async def test_secret_is_encrypted_without_persisting_plaintext_or_master_key(database, service):
    request = key_request()
    result = await service.create(request, "create")
    credential_id = result.body["id"]
    assert_design_schema("Credential", result.body)
    assert "secret" not in result.body
    assert (
        await service.resolve(credential_id, kind="provider_api_key", workspace_id=None)
        == request.secret.get_secret_value()
    )
    async with database.engine.connect() as connection:
        stored = (await connection.execute(select(credentials))).mappings().one()
        payload = dict(stored)
        assert isinstance(stored["ciphertext"], bytes)
        assert request.secret.get_secret_value() not in repr(payload)
        assert next(iter(service.vault.keys.values())).decode() not in repr(payload)
        retry = (await connection.execute(select(tables.idempotency))).mappings().one()
        assert request.secret.get_secret_value() not in repr(dict(retry))


async def test_concurrent_secret_imports_use_one_master_key_and_idempotent_record(service):
    results = await asyncio.gather(*[service.create(key_request(), "same") for _ in range(6)])
    assert all(result == results[0] for result in results)
    assert service.vault.creations == 1
    with pytest.raises(ServiceError) as error:
        await service.create(key_request("different-secret"), "same")
    assert error.value.code == ErrorCode.IDEMPOTENCY_CONFLICT


async def test_import_retry_does_not_require_the_keyring_again(service):
    result = await service.create(key_request(), "same")
    service.vault.accessible = False
    assert await service.create(key_request(), "same") == result
    assert (await service.get(result.body["id"])).status == "system_keyring_unavailable"


async def test_secret_replacement_requires_current_version_and_keeps_original_on_conflict(service):
    resource = (await service.create(key_request("initial"), "replace")).body
    changed = await service.replace_secret(
        resource["id"],
        SecretStr("rotated"),
        kind="provider_api_key",
        workspace_id=None,
        version=resource["version"],
    )
    assert changed.version == resource["version"] + 1
    with pytest.raises(ServiceError) as error:
        await service.replace_secret(
            resource["id"],
            SecretStr("stale"),
            kind="provider_api_key",
            workspace_id=None,
            version=resource["version"],
        )
    assert error.value.status_code == 412
    assert (
        await service.resolve(resource["id"], kind="provider_api_key", workspace_id=None)
        == "rotated"
    )


async def test_revocation_during_secret_encryption_cannot_be_overwritten(service):
    resource = (await service.create(key_request(), "revoke-race")).body
    reached, release = asyncio.Event(), asyncio.Event()
    original = service.vault.read

    async def gated(key_id):
        reached.set()
        await release.wait()
        return await original(key_id)

    service.vault.read = gated
    replacement = asyncio.create_task(
        service.replace_secret(
            resource["id"],
            SecretStr("new-secret"),
            kind="provider_api_key",
            workspace_id=None,
            version=resource["version"],
        )
    )
    await asyncio.wait_for(reached.wait(), 3)
    await service.revoke(resource["id"], resource["version"])
    release.set()
    with pytest.raises(ServiceError):
        await replacement
    assert (await service.get(resource["id"])).status == "revoked"


async def test_environment_credential_cannot_be_replaced_by_refresh(service, monkeypatch):
    monkeypatch.setenv("ZEEK_REFRESH_ENV", "current")
    resource = (
        await service.create(
            EnvironmentCredentialCreate(
                source="env",
                kind="mcp_oauth",
                write_scope=WriteScope(scope="user"),
                env_var="ZEEK_REFRESH_ENV",
            ),
            "env-refresh",
        )
    ).body
    with pytest.raises(ServiceError) as error:
        await service.replace_secret(
            resource["id"],
            SecretStr("replacement"),
            kind="mcp_oauth",
            workspace_id=None,
            version=resource["version"],
        )
    assert error.value.status_code == 503
    assert await service.resolve(resource["id"], kind="mcp_oauth", workspace_id=None) == "current"


async def test_missing_original_master_key_is_not_replaced(service):
    result = await service.create(key_request(), "first")
    service.vault.keys.clear()
    assert (await service.get(result.body["id"])).status == "system_keyring_unavailable"
    with pytest.raises(ServiceError) as error:
        await service.create(key_request("second-secret"), "second")
    assert error.value.code == ErrorCode.SYSTEM_KEYRING_UNAVAILABLE
    assert service.vault.creations == 1


async def test_swapping_valid_ciphertexts_cannot_change_a_credentials_identity(database, service):
    first = await service.create(key_request("first-secret"), "first")
    second = await service.create(key_request("second-secret"), "second")
    async with database.transaction() as transaction:
        ciphertext = await transaction.connection.scalar(
            select(credentials.c.ciphertext).where(credentials.c.id == second.body["id"])
        )
        await transaction.connection.execute(
            update(credentials)
            .where(credentials.c.id == first.body["id"])
            .values(ciphertext=ciphertext)
        )
    with pytest.raises(ServiceError) as error:
        await service.resolve(first.body["id"], kind="provider_api_key", workspace_id=None)
    assert error.value.code == ErrorCode.CREDENTIAL_UNAVAILABLE


async def test_environment_reference_is_live_and_never_requires_a_keyring(
    database, service, monkeypatch
):
    service.vault.accessible = False
    monkeypatch.delenv("ZEEK_TEST_PROVIDER_KEY", raising=False)
    request = EnvironmentCredentialCreate(
        source="env",
        kind="provider_api_key",
        write_scope=WriteScope(scope="user"),
        env_var="ZEEK_TEST_PROVIDER_KEY",
    )
    result = await service.create(request, "env")
    assert result.body["status"] == "env_missing"
    monkeypatch.setenv("ZEEK_TEST_PROVIDER_KEY", "dynamic-value")
    assert (await service.get(result.body["id"])).status == "available"
    assert (
        await service.resolve(result.body["id"], kind="provider_api_key", workspace_id=None)
        == "dynamic-value"
    )
    async with database.engine.connect() as connection:
        stored = (await connection.execute(select(credentials))).mappings().one()
        assert stored["ciphertext"] is None and stored["key_id"] is None
        assert "dynamic-value" not in repr(dict(stored))
    await service.revoke(result.body["id"], 1)
    assert os.environ["ZEEK_TEST_PROVIDER_KEY"] == "dynamic-value"
    assert (await service.get(result.body["id"])).status == "revoked"
    with pytest.raises(ServiceError, match="revoked"):
        await service.resolve(result.body["id"], kind="provider_api_key", workspace_id=None)


async def test_credential_scope_and_kind_are_enforced(database, service, tmp_path):
    workspace = await ResourceService(database).create_workspace(
        WorkspaceCreate(root_path=str(tmp_path)), "workspace"
    )
    request = key_request().model_copy(
        update={"write_scope": WriteScope(scope="workspace", workspace_id=workspace.body["id"])}
    )
    result = await service.create(request, "scoped")
    with pytest.raises(ServiceError) as error:
        await service.resolve(result.body["id"], kind="provider_api_key", workspace_id=None)
    assert error.value.code == ErrorCode.PERMISSION_DENIED
    with pytest.raises(ServiceError) as error:
        await service.resolve(
            result.body["id"], kind="github_token", workspace_id=workspace.body["id"]
        )
    assert error.value.code == ErrorCode.PERMISSION_DENIED
    assert (
        await service.resolve(
            result.body["id"], kind="provider_api_key", workspace_id=workspace.body["id"]
        )
        == "test-provider-secret-value"
    )


async def test_unsafe_keyring_backend_is_refused(monkeypatch):
    from keyring.backends.null import Keyring

    monkeypatch.setattr("keyring.get_keyring", lambda: Keyring())
    with pytest.raises(ServiceError) as error:
        await SystemKeyVault().read("test-key")
    assert error.value.code == ErrorCode.SYSTEM_KEYRING_UNAVAILABLE


async def test_oauth_token_payload_is_encrypted_as_structured_data(service):
    request = KeyringCredentialCreate.model_validate(
        {
            "source": "system_keyring",
            "kind": "mcp_oauth",
            "write_scope": {"scope": "user"},
            "secret": {
                "access_token": "test-access",
                "refresh_token": "test-refresh",
                "scopes": ["read"],
            },
        }
    )
    result = await service.create(request, "oauth")
    assert "test-access" not in str(result)
    assert await service.resolve(result.body["id"], kind="mcp_oauth", workspace_id=None) == {
        "access_token": "test-access",
        "refresh_token": "test-refresh",
        "scopes": ["read"],
    }
