"""Scope-bound encrypted credential storage and live environment references."""

import asyncio
import json
import os

from cryptography.fernet import Fernet, InvalidToken
from pydantic import JsonValue, SecretStr
from sqlalchemy import insert, select
from sqlalchemy.engine import RowMapping

from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.credentials import (
    Credential,
    CredentialCreate,
    CredentialKind,
    CredentialStatus,
    KeyringCredentialCreate,
    OAuthTokenValue,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import (
    canonical_json,
    content_digest,
    new_id,
    sha256_hex,
    utc_now,
)
from zeekagent.modules.execution.internal.security.keyring import (
    KeyVault,
    SystemKeyVault,
    unavailable,
)
from zeekagent.modules.storage.api import conversation_tables as history
from zeekagent.modules.storage.api import tables as common
from zeekagent.modules.storage.api.credential_tables import credentials
from zeekagent.modules.storage.api.transactions import Database, MutationResult, Transaction


def secret_value(value: SecretStr | OAuthTokenValue) -> str | dict[str, JsonValue]:
    if isinstance(value, SecretStr):
        return value.get_secret_value()
    result: dict[str, JsonValue] = {"access_token": value.access_token.get_secret_value()}
    if value.refresh_token is not None:
        result["refresh_token"] = value.refresh_token.get_secret_value()
    if value.expires_at is not None:
        result["expires_at"] = value.expires_at.isoformat()
    result["scopes"] = [scope for scope in value.scopes]
    return result


async def credential_row(database: Database, credential_id: str) -> RowMapping:
    async with database.engine.connect() as connection:
        row = (
            (await connection.execute(select(credentials).where(credentials.c.id == credential_id)))
            .mappings()
            .one_or_none()
        )
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Credential not found.", 404)
    return row


async def validate_scope(transaction: Transaction, scope: WriteScope) -> None:
    if (
        scope.workspace_id is not None
        and await transaction.connection.scalar(
            select(history.workspaces.c.id).where(history.workspaces.c.id == scope.workspace_id)
        )
        is None
    ):
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace not found.", 404)


class CredentialService:
    def __init__(self, database: Database, vault: KeyVault | None = None) -> None:
        self.database = database
        self.vault = vault or SystemKeyVault()
        self._key_lock = asyncio.Lock()

    async def _creation_key(self) -> tuple[str, bytes]:
        async with self._key_lock:
            async with self.database.transaction() as transaction:
                key_id = await transaction.connection.scalar(
                    select(common.service_meta.c.value_json).where(
                        common.service_meta.c.key == "credential_master_key_id"
                    )
                )
                if key_id is None:
                    key_id = new_id("master")
                    await transaction.connection.execute(
                        insert(common.service_meta).values(
                            key="credential_master_key_id",
                            value_json=key_id,
                        )
                    )
                initialized = await transaction.connection.scalar(
                    select(common.service_meta.c.value_json).where(
                        common.service_meta.c.key == "credential_master_key_initialized"
                    )
                )
                has_ciphertext = await transaction.connection.scalar(
                    select(credentials.c.id)
                    .where(credentials.c.key_id == key_id, credentials.c.ciphertext.is_not(None))
                    .limit(1)
                )
            if not isinstance(key_id, str):
                raise unavailable()
            key = await self.vault.read(key_id)
            if key is None:
                if initialized or has_ciphertext:
                    raise unavailable()
                key = await self.vault.create(key_id)
                async with self.database.transaction() as transaction:
                    await transaction.connection.execute(
                        insert(common.service_meta).values(
                            key="credential_master_key_initialized",
                            value_json=True,
                        )
                    )
            return key_id, key

    async def ensure_encryption(self) -> None:
        await self._creation_key()

    async def _payload(self, row: RowMapping) -> str | dict[str, JsonValue]:
        if row["revoked_at"] is not None:
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE, "This credential was revoked.", 503
            )
        if row["source"] == "env":
            value = os.environ.get(row["env_var"])
            if not value:
                raise ServiceError(
                    ErrorCode.ENV_MISSING, "The configured environment variable is missing.", 503
                )
            return value
        key = await self.vault.read(row["key_id"])
        if key is None:
            raise unavailable()
        try:
            payload = json.loads(Fernet(key).decrypt(row["ciphertext"]))
            if (
                row["format_version"] != 1
                or payload.get("schema_version") != 1
                or payload.get("credential_id") != row["id"]
                or payload.get("scope") != row["scope"]
                or payload.get("workspace_id") != row["workspace_id"]
                or payload.get("kind") != row["kind"]
                or not isinstance(payload.get("secret"), str | dict)
            ):
                raise ValueError("Credential envelope identity does not match.")
            result: str | dict[str, JsonValue] = payload["secret"]
            return result
        except (InvalidToken, ValueError, TypeError, AttributeError):
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE,
                "The encrypted credential could not be verified.",
                503,
            ) from None

    async def require_reference(
        self,
        credential_id: str,
        *,
        kind: CredentialKind,
        workspace_id: str | None,
    ) -> RowMapping:
        """Check reference metadata without retrieving or decrypting its secret."""
        try:
            row = await credential_row(self.database, credential_id)
        except ServiceError as error:
            if error.code != ErrorCode.RESOURCE_NOT_FOUND:
                raise
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE,
                "The saved credential is missing. Select or add a credential in provider settings.",
                503,
                details={
                    "reason": "credential_missing",
                    "configuration_required": "credential_ref",
                },
            ) from error
        if row["kind"] != kind or (
            row["scope"] == "workspace" and row["workspace_id"] != workspace_id
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "This credential is not available for the requested scope and purpose.",
                403,
                details={"configuration_required": "credential_ref"},
            )
        if row["revoked_at"] is not None:
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE,
                "This credential was revoked. Select or add a credential in provider settings.",
                503,
                details={
                    "reason": "credential_revoked",
                    "configuration_required": "credential_ref",
                },
            )
        return row

    async def resolve(
        self,
        credential_id: str,
        *,
        kind: CredentialKind,
        workspace_id: str | None,
    ) -> str | dict[str, JsonValue]:
        row = await self.require_reference(credential_id, kind=kind, workspace_id=workspace_id)
        return await self._payload(row)

    async def get(self, credential_id: str) -> Credential:
        row = await credential_row(self.database, credential_id)
        resource = Credential.model_validate(row["snapshot_json"])
        if row["revoked_at"] is not None:
            return resource.model_copy(update={"status": "revoked", "diagnostics": []})
        try:
            await self._payload(row)
        except ServiceError as exc:
            status = (
                "system_keyring_unavailable"
                if exc.code == ErrorCode.SYSTEM_KEYRING_UNAVAILABLE
                else ("env_missing" if exc.code == ErrorCode.ENV_MISSING else "unavailable")
            )
            return resource.model_copy(
                update={
                    "status": status,
                    "diagnostics": [
                        Diagnostic(
                            code=exc.code.value,
                            message=exc.message,
                            severity="error",
                        )
                    ],
                }
            )
        return resource.model_copy(update={"status": "available", "diagnostics": []})

    async def create(self, request: CredentialCreate, key: str) -> MutationResult:
        semantics = request.model_dump(mode="json", exclude={"secret"})
        if isinstance(request, KeyringCredentialCreate):
            semantics["secret_digest"] = sha256_hex(secret_value(request.secret))
        replay = await self.database.replay("POST", "/api/v1/credentials", key, semantics)
        if replay is not None:
            return replay
        async with self.database.transaction() as transaction:
            await validate_scope(transaction, request.write_scope)
        key_id, master_key = (
            await self._creation_key()
            if isinstance(request, KeyringCredentialCreate)
            else (None, None)
        )

        async def create(transaction: Transaction) -> MutationResult:
            await validate_scope(transaction, request.write_scope)
            now = utc_now()
            credential_id = new_id("credential")
            ciphertext = None
            env_var = None
            status: CredentialStatus
            if isinstance(request, KeyringCredentialCreate):
                assert master_key is not None
                ciphertext = Fernet(master_key).encrypt(
                    canonical_json(
                        {
                            "schema_version": 1,
                            "credential_id": credential_id,
                            "scope": request.write_scope.scope,
                            "workspace_id": request.write_scope.workspace_id,
                            "kind": request.kind,
                            "secret": secret_value(request.secret),
                        }
                    ).encode("utf-8")
                )
                status = "available"
            else:
                env_var = request.env_var
                status = "available" if os.environ.get(env_var) else "env_missing"
            resource = Credential(
                id=credential_id,
                created_at=now,
                updated_at=now,
                source=request.source,
                kind=request.kind,
                label=request.label,
                env_var=env_var,
                status=status,
            )
            await transaction.connection.execute(
                insert(credentials).values(
                    id=resource.id,
                    version=1,
                    created_at=now.isoformat(),
                    updated_at=now.isoformat(),
                    source=request.source,
                    kind=request.kind,
                    scope=request.write_scope.scope,
                    workspace_id=request.write_scope.workspace_id,
                    env_var=env_var,
                    key_id=key_id,
                    format_version=1,
                    ciphertext=ciphertext,
                    snapshot_json=resource.model_dump(mode="json"),
                )
            )
            await self._event(transaction, resource)
            return MutationResult(
                status_code=201,
                body=resource.model_dump(mode="json"),
                headers={"Location": f"/api/v1/credentials/{resource.id}", "ETag": '"1"'},
            )

        return await self.database.mutate("POST", "/api/v1/credentials", key, semantics, create)

    async def replace_secret(
        self,
        credential_id: str,
        value: SecretStr | OAuthTokenValue,
        *,
        kind: CredentialKind,
        workspace_id: str | None,
        version: int,
    ) -> Credential:
        row = await credential_row(self.database, credential_id)
        await self.resolve(credential_id, kind=kind, workspace_id=workspace_id)
        if row["source"] != "system_keyring":
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE,
                "Environment credentials cannot be replaced by the service.",
                503,
            )
        master = await self.vault.read(row["key_id"])
        if master is None:
            raise unavailable()
        ciphertext = Fernet(master).encrypt(
            canonical_json(
                {
                    "schema_version": 1,
                    "credential_id": credential_id,
                    "scope": row["scope"],
                    "workspace_id": row["workspace_id"],
                    "kind": kind,
                    "secret": secret_value(value),
                }
            ).encode()
        )
        async with self.database.transaction() as transaction:
            current = (
                (
                    await transaction.connection.execute(
                        select(credentials).where(credentials.c.id == credential_id)
                    )
                )
                .mappings()
                .one()
            )
            if current["revoked_at"] is not None:
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE, "This credential was revoked.", 503
                )
            resource = Credential.model_validate(current["snapshot_json"]).model_copy(
                update={
                    "version": version + 1,
                    "updated_at": utc_now(),
                    "status": "available",
                    "diagnostics": [],
                }
            )
            await transaction.update_versioned(
                credentials,
                credential_id,
                version,
                {
                    "updated_at": resource.updated_at.isoformat(),
                    "ciphertext": ciphertext,
                    "snapshot_json": resource.model_dump(mode="json"),
                },
            )
            await self._event(transaction, resource)
            return resource

    async def revoke(self, credential_id: str, version: int) -> None:
        async with self.database.transaction() as transaction:
            row = (
                (
                    await transaction.connection.execute(
                        select(credentials).where(credentials.c.id == credential_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Credential not found.", 404)
            now = utc_now()
            resource = Credential.model_validate(row["snapshot_json"]).model_copy(
                update={
                    "version": version + 1,
                    "updated_at": now,
                    "status": "revoked",
                    "diagnostics": [],
                }
            )
            await transaction.update_versioned(
                credentials,
                credential_id,
                version,
                {
                    "updated_at": now.isoformat(),
                    "revoked_at": now.isoformat(),
                    "ciphertext": None,
                    "snapshot_json": resource.model_dump(mode="json"),
                },
            )
            await self._event(transaction, resource)

    async def _event(self, transaction: Transaction, resource: Credential) -> None:
        await transaction.append_event(
            EventDraft(
                type="configuration.changed",
                payload={
                    "resource_kind": "credential",
                    "resource_id": resource.id,
                    "version": resource.version,
                    "config_digest": content_digest(resource.model_dump(mode="json")),
                },
            )
        )
