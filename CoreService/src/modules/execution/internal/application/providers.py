"""Manage file-backed provider definitions and explicit endpoint activations."""

import asyncio
from pathlib import Path
from typing import Literal

from pydantic import Field, JsonValue
from sqlalchemy import insert, select

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import ModelDiscoveryJobResult
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.providers import (
    ModelPage,
    Provider,
    ProviderCreate,
    ProviderFileEntry,
    ProviderPage,
    ProviderPatch,
)
from zeekagent.domain.serialization import content_digest, new_id, sha256_hex, utc_now
from zeekagent.modules.capabilities.files.api.atomic_file import ConfigurationRevision
from zeekagent.modules.contracts.api.provider_identity import activation_digest, provider_id
from zeekagent.modules.execution.internal.application.credentials import CredentialService
from zeekagent.modules.execution.internal.application.provider_dependencies import (
    check_provider_dependencies,
)
from zeekagent.modules.execution.internal.configuration.mutations import ConfigurationMutations
from zeekagent.modules.execution.internal.configuration.provider_catalog import (
    ProviderCatalog,
    provider_row,
    publish_provider,
)
from zeekagent.modules.storage.api.discovery_tables import discoveries
from zeekagent.modules.storage.api.pagination import Paginator
from zeekagent.modules.storage.api.provider_tables import providers
from zeekagent.modules.storage.api.tables import idempotency
from zeekagent.modules.storage.api.transactions import (
    Database,
    MutationResult,
    Transaction,
    request_fingerprint,
)


class ProviderMutation(StrictModel):
    resource_kind: Literal["provider"] = "provider"
    action: Literal["create", "patch", "delete"]
    root: str
    workspace_id: str | None
    entry: ProviderFileEntry
    expected_version: int | None = None
    activation: str | None = None
    idempotency_key: str | None = None
    request: dict[str, JsonValue] = Field(default_factory=dict)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class ProviderService:
    def __init__(
        self, database: Database, settings: AppSettings, credentials: CredentialService
    ) -> None:
        self.database = database
        self.credentials = credentials
        self.catalog = ProviderCatalog(database, settings)
        self.mutations = ConfigurationMutations(database, settings.data_dir / "configuration-locks")
        self.paginator = Paginator(database)
        self.lock = asyncio.Lock()
        self.diagnostics: list[Diagnostic] = []

    async def _finalize(
        self, transaction: Transaction, payload: dict[str, JsonValue]
    ) -> MutationResult:
        change = ProviderMutation.model_validate(payload)
        identity = provider_id(change.entry, change.workspace_id)
        previous = await provider_row(transaction, identity)
        if change.expected_version is not None and (
            previous is None or previous["version"] != change.expected_version
        ):
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT,
                "The provider version changed during the source write.",
                412,
            )
        if change.action == "create" and previous is not None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The provider identity already exists.", 409
            )
        resource = await publish_provider(
            transaction,
            Path(change.root),
            change.workspace_id,
            change.entry,
            activation=change.activation,
            deleted=change.action == "delete",
        )
        resource = resource.model_copy(
            update={"diagnostics": [*resource.diagnostics, *change.diagnostics]}
        )
        result = MutationResult(
            status_code=201
            if change.action == "create"
            else (204 if change.action == "delete" else 200),
            body={} if change.action == "delete" else resource.model_dump(mode="json"),
            headers={}
            if change.action == "delete"
            else {"ETag": f'"{resource.version}"', "Location": "/api/v1/providers/" + resource.id},
        )
        if change.idempotency_key is not None:
            await transaction.connection.execute(
                insert(idempotency).values(
                    method="POST",
                    normalized_path="/api/v1/providers",
                    key=change.idempotency_key,
                    request_hash=request_fingerprint(change.request),
                    response_json=result.model_dump(mode="json"),
                    created_at=utc_now().isoformat(),
                )
            )
        return result

    async def _recover(self) -> None:
        self.diagnostics = []
        for operation_id in await self.mutations.pending():
            row = await self.mutations.get(operation_id)
            if row["payload_json"].get("resource_kind") != "provider":
                continue
            try:
                await self.mutations.apply(operation_id, self._finalize)
            except (ServiceError, OSError) as error:
                self.diagnostics.append(
                    Diagnostic(
                        code="configuration_recovery_required",
                        message=error.message
                        if isinstance(error, ServiceError)
                        else "A configuration file write is unavailable.",
                        severity="error",
                        details={"operation_id": operation_id},
                    )
                )

    async def recover(self) -> None:
        async with self.lock:
            await self._recover()
            from zeekagent.modules.execution.internal.application.provider_scope_migration import (
                ProviderScopeMigrationService,
            )

            await ProviderScopeMigrationService(self).recover()

    async def _credential_diagnostics(
        self, entry: ProviderFileEntry, workspace_id: str | None
    ) -> list[Diagnostic]:
        references = {entry.definition.credential_ref}
        if entry.definition.embedding_profile is not None:
            references.add(entry.definition.embedding_profile.credential_ref)
        diagnostics = []
        if entry.definition.sdk_runtime_ref is not None:
            from zeekagent.modules.capabilities.models.api.sdk_environments import SDKEnvironments

            try:
                await asyncio.to_thread(
                    SDKEnvironments(self.catalog.settings.data_dir).resolve,
                    entry.definition.sdk_runtime_ref,
                    entry.definition.integration_id or "",
                )
            except ServiceError as error:
                diagnostics.append(
                    Diagnostic(
                        code="sdk_runtime_unavailable",
                        message=error.message,
                        severity="warning",
                        path="definition.sdk_runtime_ref",
                    )
                )
        for reference in sorted(item for item in references if item is not None):
            try:
                await self.credentials.resolve(
                    reference, kind="provider_api_key", workspace_id=workspace_id
                )
            except ServiceError as error:
                diagnostics.append(
                    Diagnostic(
                        code=error.code.value,
                        message=error.message,
                        severity="warning",
                        details={"credential_ref": reference},
                    )
                )
        return diagnostics

    async def _get(self, resource_id: str) -> tuple[Provider, ProviderFileEntry]:
        row = await self.catalog.row(resource_id)
        await self.catalog.refresh(row["workspace_id"])
        row = await self.catalog.row(resource_id)
        resource = Provider.model_validate(row["snapshot_json"])
        entry = ProviderFileEntry.model_validate(row["entry_json"])
        diagnostics = await self._credential_diagnostics(entry, row["workspace_id"])
        return resource.model_copy(
            update={"diagnostics": [*resource.diagnostics, *diagnostics]}
        ), entry

    async def get(self, resource_id: str) -> Provider:
        async with self.lock:
            await self._recover()
            return (await self._get(resource_id))[0]

    async def create(self, request: ProviderCreate, key: str) -> MutationResult:
        semantics = request.model_dump(mode="json")
        async with self.lock:
            replay = await self.database.replay("POST", "/api/v1/providers", key, semantics)
            if replay is not None:
                return replay
            operation_id = "provider-create_" + sha256_hex({"key": key})
            try:
                pending = await self.mutations.get(operation_id)
            except ServiceError as error:
                if error.status_code != 404:
                    raise
            else:
                if pending["payload_json"].get("request") != semantics:
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "This key has different provider semantics.",
                        409,
                    )
                return await self.mutations.apply(operation_id, self._finalize)
            await self._recover()
            scope_id = request.write_scope.workspace_id
            revision = await self.catalog.refresh(scope_id)
            if request.definition.name in revision.document.providers:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "This source already defines the provider name.",
                    409,
                )
            entry = ProviderFileEntry(
                id=new_id("source"), enabled=request.enabled, definition=request.definition
            )
            document = revision.document.model_copy(deep=True)
            document.providers[entry.definition.name] = entry
            change = ProviderMutation(
                action="create",
                root=str(revision.root),
                workspace_id=scope_id,
                entry=entry,
                activation=activation_digest(entry.definition, scope_id) if entry.enabled else None,
                idempotency_key=key,
                request=semantics,
                diagnostics=await self._credential_diagnostics(entry, scope_id),
            )
            await self.mutations.prepare(
                operation_id, revision, document, change.model_dump(mode="json")
            )
            return await self.mutations.apply(operation_id, self._finalize)

    async def patch(self, resource_id: str, request: ProviderPatch, version: int) -> MutationResult:
        async with self.lock:
            await self._recover()
            resource, old_entry = await self._get(resource_id)
            self._version(resource, version)
            revision = await self.catalog.read(resource.source.scope_id)
            self._revision(resource, revision)
            patched_entry = old_entry.model_dump(mode="json")
            patched_entry.update(request.model_dump(mode="json", exclude_unset=True))
            entry = ProviderFileEntry.model_validate(patched_entry)
            if (
                entry.definition.name != old_entry.definition.name
                and entry.definition.name in revision.document.providers
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The new provider name already exists.", 409
                )
            if old_entry.id is None and entry.definition.name != old_entry.definition.name:
                entry = entry.model_copy(update={"id": old_entry.definition.name})
            document = revision.document.model_copy(deep=True)
            del document.providers[old_entry.definition.name]
            document.providers[entry.definition.name] = entry
            row = await self.catalog.row(resource_id)
            activation = row["activation_digest"]
            if not entry.enabled:
                activation = None
            elif request.enabled is True or (resource.enabled and request.definition is not None):
                activation = activation_digest(entry.definition, resource.source.scope_id)
            change = ProviderMutation(
                action="patch",
                root=str(revision.root),
                workspace_id=resource.source.scope_id,
                entry=entry,
                expected_version=version,
                activation=activation,
                diagnostics=await self._credential_diagnostics(entry, resource.source.scope_id),
            )
            operation_id = new_id("provider-patch")
            await self.mutations.prepare(
                operation_id, revision, document, change.model_dump(mode="json")
            )
            return await self.mutations.apply(operation_id, self._finalize)

    async def delete(self, resource_id: str, version: int) -> None:
        async with self.lock:
            await self._recover()
            resource, entry = await self._get(resource_id)
            self._version(resource, version)
            await check_provider_dependencies(self.catalog, resource, entry)
            revision = await self.catalog.read(resource.source.scope_id)
            self._revision(resource, revision)
            document = revision.document.model_copy(deep=True)
            del document.providers[entry.definition.name]
            change = ProviderMutation(
                action="delete",
                root=str(revision.root),
                workspace_id=resource.source.scope_id,
                entry=entry,
                expected_version=version,
            )
            operation_id = new_id("provider-delete")
            await self.mutations.prepare(
                operation_id, revision, document, change.model_dump(mode="json")
            )
            await self.mutations.apply(operation_id, self._finalize)

    @staticmethod
    def _revision(resource: Provider, revision: ConfigurationRevision) -> None:
        entries = [
            entry
            for entry in revision.document.providers.values()
            if provider_id(entry, resource.source.scope_id) == resource.id
        ]
        if (
            len(entries) != 1
            or content_digest(entries[0].model_dump(mode="json")) != resource.source.digest
        ):
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT,
                "The provider source changed before the write was prepared.",
                412,
            )

    @staticmethod
    def _version(resource: Provider, version: int) -> None:
        if resource.version != version:
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT,
                "The provider version changed.",
                412,
                details={"expected_version": version, "current_version": resource.version},
            )

    async def list(
        self,
        workspace_id: str | None,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> ProviderPage:
        async with self.lock:
            values: list[dict[str, JsonValue]] = []
            if cursor is None and snapshot_cursor is None:
                await self._recover()
                await self.catalog.refresh(None)
                if workspace_id is not None:
                    await self.catalog.refresh(workspace_id)
                async with self.database.engine.connect() as connection:
                    rows = (
                        (
                            await connection.execute(
                                select(providers)
                                .where(
                                    providers.c.deleted.is_(False),
                                    (providers.c.workspace_id.is_(None))
                                    | (providers.c.workspace_id == workspace_id),
                                )
                                .order_by(providers.c.workspace_id, providers.c.source_key)
                            )
                        )
                        .mappings()
                        .all()
                    )
                effective = {}
                for row in rows:
                    resource = Provider.model_validate(row["snapshot_json"])
                    extra = await self._credential_diagnostics(
                        ProviderFileEntry.model_validate(row["entry_json"]), row["workspace_id"]
                    )
                    effective[resource.definition.name] = resource.model_copy(
                        update={"diagnostics": [*resource.diagnostics, *extra]}
                    )
                values = [effective[name].model_dump(mode="json") for name in sorted(effective)]

            async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
                return values

            page = await self.paginator.page(
                {"kind": "providers", "workspace_id": workspace_id},
                reader,
                limit=limit,
                cursor=cursor,
                snapshot_cursor=snapshot_cursor,
            )
            return ProviderPage.model_validate(page.model_dump())

    async def models(
        self,
        resource_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> ModelPage:
        values: list[dict[str, JsonValue]] = []
        if cursor is None and snapshot_cursor is None:
            resource = await self.get(resource_id)
            values = [item.model_dump(mode="json") for item in resource.definition.model_profiles]
            async with self.database.engine.connect() as connection:
                cached = await connection.scalar(
                    select(discoveries.c.result_json).where(
                        discoveries.c.provider_id == resource_id,
                        discoveries.c.target_digest
                        == activation_digest(resource.definition, resource.source.scope_id),
                    )
                )
            if cached is not None:
                declared = {item.name for item in resource.definition.model_profiles}
                values.extend(
                    item.model_dump(mode="json")
                    for item in ModelDiscoveryJobResult.model_validate(cached).models
                    if item.name not in declared
                )

        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            return values

        page = await self.paginator.page(
            {"kind": "provider_models", "provider_id": resource_id},
            reader,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return ModelPage.model_validate(page.model_dump())
