"""Project current source files into versioned provider resources without rewriting them."""

import asyncio
import os
from pathlib import Path

from sqlalchemy import insert, select
from sqlalchemy.engine import RowMapping

from zeekagent.config import AppSettings
from zeekagent.domain.configuration import ResourceSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.providers import Provider, ProviderFileEntry
from zeekagent.domain.serialization import content_digest, utc_now
from zeekagent.modules.capabilities.files.api.atomic_file import (
    ConfigurationRevision,
    read_revision,
)
from zeekagent.modules.capabilities.files.api.files import configuration_path
from zeekagent.modules.contracts.api.provider_identity import activation_digest, provider_id
from zeekagent.modules.storage.api.configuration_tables import configuration_mutations
from zeekagent.modules.storage.api.conversation_tables import workspaces
from zeekagent.modules.storage.api.provider_tables import provider_versions, providers
from zeekagent.modules.storage.api.transactions import Database, Transaction


async def provider_row(transaction: Transaction, resource_id: str) -> RowMapping | None:
    return (
        (
            await transaction.connection.execute(
                select(providers).where(providers.c.id == resource_id)
            )
        )
        .mappings()
        .one_or_none()
    )


async def publish_provider(
    transaction: Transaction,
    root: Path,
    workspace_id: str | None,
    entry: ProviderFileEntry,
    *,
    activation: str | None,
    deleted: bool = False,
) -> Provider:
    resource_id = provider_id(entry, workspace_id)
    previous = await provider_row(transaction, resource_id)
    if previous is not None and previous["root"] != str(root):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "Provider identity changed source roots.", 409
        )
    authorized = workspace_id is None or activation == activation_digest(
        entry.definition, workspace_id
    )
    enabled = entry.enabled and authorized and not deleted
    diagnostics = []
    if entry.enabled and not authorized and not deleted:
        diagnostics = [
            Diagnostic(
                code="activation_required",
                message="Enable this workspace provider explicitly before use.",
                severity="warning",
            )
        ]
    now = utc_now()
    resource = Provider(
        id=resource_id,
        version=previous["version"] + 1 if previous else 1,
        created_at=previous["created_at"] if previous else now,
        updated_at=now,
        definition=entry.definition,
        source=ResourceSource(
            scope="workspace_zeek" if workspace_id else "user_zeek",
            scope_id=workspace_id,
            path=str(configuration_path(root, workspace=workspace_id is not None)),
            qualified_name=f"workspace:{workspace_id}:{entry.definition.name}"
            if workspace_id
            else "user:" + entry.definition.name,
            writable=True,
            digest=content_digest(entry.model_dump(mode="json")),
        ),
        enabled=enabled,
        diagnostics=diagnostics,
    )
    value = resource.model_dump(mode="json")
    values = {
        "root": str(root),
        "workspace_id": workspace_id,
        "source_key": entry.definition.name,
        "entry_json": entry.model_dump(mode="json"),
        "activation_digest": activation,
        "deleted": deleted,
        "snapshot_json": value,
        "updated_at": now.isoformat(),
    }
    if previous is None:
        await transaction.connection.execute(
            insert(providers).values(
                id=resource_id,
                version=1,
                created_at=now.isoformat(),
                **values,
            )
        )
    else:
        await transaction.update_versioned(providers, resource_id, previous["version"], values)
    await transaction.connection.execute(
        insert(provider_versions).values(
            provider_id=resource_id, version=resource.version, snapshot_json=value
        )
    )
    await transaction.append_event(
        EventDraft(
            type="configuration.changed",
            payload={
                "resource_kind": "provider",
                "resource_id": resource_id,
                "version": resource.version,
                "config_digest": resource.source.digest,
            },
        )
    )
    return resource


class ProviderCatalog:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.database = database
        self.settings = settings

    async def root(self, workspace_id: str | None) -> Path:
        if workspace_id is None:
            return self.settings.data_dir
        async with self.database.engine.connect() as connection:
            root = await connection.scalar(
                select(workspaces.c.canonical_root).where(workspaces.c.id == workspace_id)
            )
        if root is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace not found.", 404)
        return Path(root)

    async def read(self, workspace_id: str | None) -> ConfigurationRevision:
        return await asyncio.to_thread(
            read_revision, await self.root(workspace_id), workspace=workspace_id is not None
        )

    async def refresh(self, workspace_id: str | None) -> ConfigurationRevision:
        revision = await self.read(workspace_id)
        async with self.database.transaction() as transaction:
            path = configuration_path(revision.root, workspace=workspace_id is not None)
            pending = await transaction.connection.scalar(
                select(configuration_mutations.c.id).where(
                    configuration_mutations.c.pending_path == os.path.normcase(str(path.absolute()))
                )
            )
            if pending is not None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "The source configuration has an unfinished write.",
                    503,
                    details={"operation_id": pending},
                )
            rows = (
                (
                    await transaction.connection.execute(
                        select(providers).where(providers.c.workspace_id == workspace_id)
                    )
                )
                .mappings()
                .all()
            )
            previous = {row["id"]: row for row in rows}
            present = set()
            for entry in revision.document.providers.values():
                identity = provider_id(entry, workspace_id)
                present.add(identity)
                row = previous.get(identity)
                activation = row["activation_digest"] if row else None
                if not entry.enabled or activation != activation_digest(
                    entry.definition, workspace_id
                ):
                    activation = None
                if (
                    row is not None
                    and not row["deleted"]
                    and row["entry_json"] == entry.model_dump(mode="json")
                    and row["activation_digest"] == activation
                ):
                    continue
                await publish_provider(
                    transaction, revision.root, workspace_id, entry, activation=activation
                )
            for row in rows:
                if row["id"] not in present and not row["deleted"]:
                    await publish_provider(
                        transaction,
                        revision.root,
                        workspace_id,
                        ProviderFileEntry.model_validate(row["entry_json"]),
                        activation=None,
                        deleted=True,
                    )
        return revision

    async def row(self, resource_id: str) -> RowMapping:
        async with self.database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        select(providers).where(
                            providers.c.id == resource_id, providers.c.deleted.is_(False)
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Provider not found.", 404)
        return row
