"""Typed provider-migration inventory and transactional metadata publication."""

import base64
from typing import Any

from pydantic import JsonValue
from sqlalchemy import insert, select

from zeekagent.adapters.storage.api.resource_records import configuration_event, session_record
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.credential_tables import credentials
from zeekagent.adapters.storage.internal.persistence.tables import idempotency
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    MutationResult,
    Transaction,
    request_fingerprint,
)
from zeekagent.domain.credentials import Credential
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import content_digest, utc_now


class ProviderScopeStore:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def inventory(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        async with self.database.engine.connect() as connection:
            projects = (await connection.execute(select(workspaces))).mappings().all()
            consumers = (
                (await connection.execute(select(sessions).where(sessions.c.deleted_at.is_(None))))
                .mappings()
                .all()
            )
        return [dict(row) for row in projects], [dict(row) for row in consumers]

    async def credential(self, identifier: str) -> dict[str, Any]:
        async with self.database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        select(credentials).where(credentials.c.id == identifier)
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE, "The saved credential is missing.", 503
            )
        return dict(row)

    async def publish_credentials(self, transaction: Transaction, copies: list[Any]) -> None:
        for copy in copies:
            current = (
                (
                    await transaction.connection.execute(
                        select(credentials).where(credentials.c.id == copy["source_id"])
                    )
                )
                .mappings()
                .one()
            )
            if current["version"] != copy["source_version"] or current["revoked_at"] is not None:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "A credential changed during migration.", 412
                )
            resource = Credential.model_validate(copy["resource"])
            now = resource.created_at.isoformat()
            await transaction.connection.execute(
                insert(credentials).values(
                    id=resource.id,
                    version=1,
                    created_at=now,
                    updated_at=now,
                    source=resource.source,
                    kind=resource.kind,
                    scope=copy["scope"],
                    workspace_id=copy["workspace_id"],
                    env_var=copy["env_var"],
                    key_id=copy["key_id"],
                    format_version=1,
                    ciphertext=base64.b64decode(copy["ciphertext"]) if copy["ciphertext"] else None,
                    snapshot_json=resource.model_dump(mode="json"),
                )
            )
            await transaction.append_event(
                EventDraft(
                    type="configuration.changed",
                    payload={
                        "resource_kind": "credential",
                        "resource_id": resource.id,
                        "version": 1,
                        "config_digest": content_digest(resource.model_dump(mode="json")),
                    },
                )
            )

    async def publish_sessions(self, transaction: Transaction, changes: list[Any]) -> None:
        for change in changes:
            now = utc_now().isoformat()
            await transaction.update_versioned(
                sessions,
                change["id"],
                change["version"],
                {"model_ref": change["model_ref"], "updated_at": now},
            )
            row = (
                (
                    await transaction.connection.execute(
                        select(sessions).where(sessions.c.id == change["id"])
                    )
                )
                .mappings()
                .one()
            )
            resource = session_record(row)
            await configuration_event(transaction, "session", resource)

    async def save_replay(
        self,
        transaction: Transaction,
        path: str,
        key: str,
        request: dict[str, JsonValue],
        result: MutationResult,
    ) -> None:
        await transaction.connection.execute(
            insert(idempotency).values(
                method="POST",
                normalized_path=path,
                key=key,
                request_hash=request_fingerprint(request),
                response_json=result.model_dump(mode="json"),
                created_at=utc_now().isoformat(),
            )
        )
