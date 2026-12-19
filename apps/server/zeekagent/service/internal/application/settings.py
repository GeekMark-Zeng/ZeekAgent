"""Versioned settings views and recoverable writes to their owning configuration files."""

import asyncio
from copy import deepcopy
from typing import Any

from pydantic import BaseModel, JsonValue, ValidationError
from sqlalchemy import insert, select

from zeekagent.adapters.engines.runtime.execution.api.mutations import ConfigurationMutations
from zeekagent.adapters.engines.runtime.execution.api.provider_catalog import ProviderCatalog
from zeekagent.adapters.filesystem.api.atomic_file import (
    ConfigurationRevision,
    bytes_digest,
    serialize_document,
)
from zeekagent.adapters.filesystem.api.files import configuration_path, document_digest
from zeekagent.adapters.storage.api.conversation_tables import workspaces
from zeekagent.adapters.storage.api.resource_records import workspace_record
from zeekagent.adapters.storage.api.settings_tables import read_settings_view, settings_views
from zeekagent.adapters.storage.api.tables import idempotency
from zeekagent.adapters.storage.api.transactions import (
    Database,
    MutationResult,
    Transaction,
    request_fingerprint,
)
from zeekagent.config import AppSettings
from zeekagent.domain.configuration import ResourceSource
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.models import Diagnostic, MemorySettings, SearchSettings
from zeekagent.domain.serialization import content_digest, sha256_hex, utc_now
from zeekagent.domain.settings import (
    EffectiveConfiguration,
    ServiceSettings,
    SettingsPatch,
    SettingsRecord,
    WorkspaceConfigurationPatch,
)

FIELDS = {
    "harness_mode",
    "default_model_ref",
    "limits",
    "search",
    "memory",
    "pipeline",
    "context",
    "exports",
    "working_copies",
    "forks",
    "installations",
    "allowed_origins",
}


def merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(base)
    for key, value in patch.items():
        result[key] = (
            merge(result[key], value)
            if isinstance(result.get(key), dict) and isinstance(value, dict)
            else deepcopy(value)
        )
    return result


def reset_overrides(settings: dict[str, Any], paths: list[str]) -> dict[str, Any]:
    result = deepcopy(settings)
    for path in paths:
        group, _, field = path.partition(".")
        if not field:
            result.pop(group, None)
        elif isinstance(result.get(group), dict):
            result[group].pop(field, None)
            if not result[group]:
                result.pop(group)
    return result


class SettingsService:
    def __init__(self, database: Database, baseline: AppSettings, running: AppSettings) -> None:
        self.database, self.baseline, self.running = database, baseline, running
        self.catalog = ProviderCatalog(database, running)
        self.mutations = ConfigurationMutations(database, running.data_dir / "configuration-locks")
        self.lock = asyncio.Lock()
        self.recovery_errors: dict[str, Diagnostic] = {}

    def diagnostics(self, effective: dict[str, Any]) -> list[Diagnostic]:
        changed = [
            name
            for name in (
                "limits",
                "exports",
                "working_copies",
                "forks",
                "installations",
                "allowed_origins",
            )
            if effective[name] != self.running.model_dump(mode="json")[name]
        ]
        return [
            *self.recovery_errors.values(),
            *(
                [
                    Diagnostic(
                        code="settings_restart_required",
                        severity="info",
                        message="Restart to apply process-level settings.",
                        details={"sections": [name for name in changed]},
                    )
                ]
                if changed
                else []
            ),
        ]

    async def sources(
        self, scope: str | None
    ) -> tuple[ConfigurationRevision, ConfigurationRevision | None]:
        user = await self.catalog.read(None)
        workspace = await self.catalog.read(scope) if scope is not None else None
        return user, workspace

    def record(
        self,
        scope: str | None,
        user: ConfigurationRevision,
        workspace: ConfigurationRevision | None,
    ) -> SettingsRecord:
        baseline = {
            **self.baseline.model_dump(mode="json"),
        }
        defaults = {name: baseline.get(name) for name in FIELDS}
        defaults["harness_mode"] = "standard"
        effective = merge(
            defaults,
            {name: value for name, value in user.document.settings.items() if name in FIELDS},
        )
        inherited: dict[str, Any] = {}
        additions: dict[str, Any] = {}
        try:
            validated = ServiceSettings(
                id="settings", created_at=utc_now(), updated_at=utc_now(), **effective
            )
            effective = validated.model_dump(mode="json", include=FIELDS)
            if workspace is not None:
                selected = {
                    name: value
                    for name, value in workspace.document.settings.items()
                    if name in WorkspaceConfigurationPatch.model_fields and name != "reset_fields"
                }
                additions = (
                    WorkspaceConfigurationPatch.model_validate(selected).model_dump(
                        mode="json", exclude_unset=True
                    )
                    if selected
                    else {}
                )
                inherited = {
                    **effective,
                    "model_ref": effective["default_model_ref"],
                    "execution_mode": "trusted_local",
                }
                effective = merge(inherited, additions)
                schemas: list[tuple[str, type[BaseModel]]] = [
                    ("memory", MemorySettings),
                    ("search", SearchSettings),
                    ("context", ContextSettings),
                ]
                for name, schema in schemas:
                    effective[name] = schema.model_validate(effective[name]).model_dump(mode="json")
        except (ValidationError, ValueError) as error:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The stored settings do not satisfy their schema.", 422
            ) from error
        layers = [
            ResourceSource(
                scope="builtin",
                qualified_name="builtin:settings",
                writable=False,
                digest=content_digest(defaults),
            )
        ]
        for revision in [user, *([workspace] if workspace is not None else [])]:
            layers.append(
                ResourceSource(
                    scope="workspace_zeek" if revision.workspace else "user_zeek",
                    scope_id=scope if revision.workspace else None,
                    path=str(configuration_path(revision.root, workspace=revision.workspace)),
                    qualified_name="workspace:settings" if revision.workspace else "user:settings",
                    writable=True,
                    digest=document_digest(revision.document),
                )
            )
        now = utc_now()
        return SettingsRecord(
            id="settings-service" if scope is None else "settings-" + scope,
            created_at=now,
            updated_at=now,
            scope_id=scope,
            config_digest=content_digest(
                {
                    "effective": effective,
                    "sources": [user.digest, workspace.digest if workspace else None],
                }
            ),
            effective=effective,
            source_layers=layers,
            inherited=inherited,
            overrides=additions,
        )

    async def publish(self, transaction: Transaction, record: SettingsRecord) -> SettingsRecord:
        current = await read_settings_view(transaction.connection, record.id)
        if current is not None and current.config_digest == record.config_digest:
            return self.with_revision(record, current)
        if current is not None:
            record = record.model_copy(
                update={"created_at": current.created_at, "version": current.version + 1}
            )
        values = {
            "version": record.version,
            "created_at": record.created_at.isoformat(),
            "updated_at": record.updated_at.isoformat(),
            "scope_id": record.scope_id,
            "snapshot_json": record.model_dump(mode="json"),
        }
        if current is None:
            await transaction.connection.execute(
                insert(settings_views).values(id=record.id, **values)
            )
        else:
            await transaction.update_versioned(
                settings_views,
                record.id,
                current.version,
                {key: value for key, value in values.items() if key != "version"},
            )
        if record.scope_id is not None:
            row = (
                (
                    await transaction.connection.execute(
                        select(workspaces).where(workspaces.c.id == record.scope_id)
                    )
                )
                .mappings()
                .one()
            )
            workspace = workspace_record(row)
            if workspace.configuration_version != record.version:
                await transaction.update_versioned(
                    workspaces,
                    workspace.id,
                    workspace.version,
                    {
                        "configuration_version": record.version,
                        "updated_at": record.updated_at.isoformat(),
                    },
                )
        await transaction.append_event(
            EventDraft(
                type="configuration.changed",
                payload={
                    "resource_kind": "settings",
                    "resource_id": record.id,
                    "version": record.version,
                    "config_digest": record.config_digest,
                },
            )
        )
        return record

    @staticmethod
    def with_revision(record: SettingsRecord, stored: SettingsRecord) -> SettingsRecord:
        return record.model_copy(
            update={
                "version": stored.version,
                "created_at": stored.created_at,
                "updated_at": stored.updated_at,
            }
        )

    def response(self, record: SettingsRecord) -> ServiceSettings | EffectiveConfiguration:
        if record.scope_id is not None:
            return EffectiveConfiguration(
                version=record.version,
                config_digest=record.config_digest,
                effective=record.effective,
                source_layers=record.source_layers,
                inherited=record.inherited,
                overrides=record.overrides,
                diagnostics=self.diagnostics(record.effective),
            )
        return ServiceSettings.model_validate(
            {
                "id": record.id,
                "version": record.version,
                "created_at": record.created_at,
                "updated_at": record.updated_at,
                **record.effective,
                "available_harness_modes": ["standard"]
                if "sim_harness" in self.running.harness_disabled
                else ["standard", "sim"],
                "diagnostics": self.diagnostics(record.effective),
            }
        )

    async def coordination_memory_settings(self) -> MemorySettings:
        result = await self.get(None)
        assert isinstance(result, ServiceSettings)
        return result.memory

    async def get(self, scope: str | None) -> ServiceSettings | EffectiveConfiguration:
        async with self.lock:
            await self.recover(scope)
            user, workspace = await self.sources(scope)
            record = self.record(scope, user, workspace)
            async with self.database.engine.connect() as connection:
                stored = await read_settings_view(connection, record.id)
            if stored is not None and stored.config_digest == record.config_digest:
                return self.response(self.with_revision(record, stored))
            async with self.database.transaction() as transaction:
                record = await self.publish(transaction, record)
            return self.response(record)

    async def finalize(
        self, transaction: Transaction, payload: dict[str, JsonValue]
    ) -> MutationResult:
        record = SettingsRecord.model_validate(payload["record"])
        current = await transaction.connection.scalar(
            select(settings_views.c.version).where(settings_views.c.id == record.id)
        )
        if current != payload["expected_version"]:
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT,
                "The settings version changed during its source write.",
                412,
            )
        record = await self.publish(transaction, record)
        response = MutationResult(
            status_code=200,
            body=self.response(record).model_dump(mode="json"),
            headers={"ETag": f'"{record.version}"'},
        )
        request = payload["request"]
        assert isinstance(request, dict)
        await transaction.connection.execute(
            insert(idempotency).values(
                method="PATCH",
                normalized_path=payload["path"],
                key=payload["key"],
                request_hash=request_fingerprint(
                    request, {"If-Match": f'"{payload["expected_version"]}"'}
                ),
                response_json=response.model_dump(mode="json"),
                created_at=utc_now().isoformat(),
            )
        )
        return response

    async def recover(self, scope: str | None = "*") -> None:
        for identifier in await self.mutations.pending():
            operation = await self.mutations.get(identifier)
            payload = operation["payload_json"]
            if payload.get("resource_kind") != "settings":
                continue
            owner = payload["record"]["scope_id"]
            if scope != "*" and owner != scope:
                continue
            try:
                await self.mutations.apply(identifier, self.finalize)
                self.recovery_errors.pop(identifier, None)
            except (ServiceError, OSError):
                self.recovery_errors[identifier] = Diagnostic(
                    code="settings_recovery_required",
                    severity="error",
                    message="A settings source has a pending write that cannot be recovered.",
                    details={"operation_id": identifier, "scope_id": owner},
                )
                if scope != "*":
                    raise

    async def patch(
        self,
        scope: str | None,
        request: SettingsPatch | WorkspaceConfigurationPatch,
        version: int,
        key: str,
    ) -> MutationResult:
        path = (
            "/api/v1/service/settings"
            if scope is None
            else f"/api/v1/workspaces/{scope}/configuration"
        )
        semantics = request.model_dump(mode="json", exclude_unset=True)
        async with self.lock:
            await self.recover(scope)
            replay = await self.database.replay(
                "PATCH", path, key, semantics, semantic_headers={"If-Match": f'"{version}"'}
            )
            if replay is not None:
                return replay
            user, workspace = await self.sources(scope)
            current = self.record(scope, user, workspace)
            async with self.database.transaction() as transaction:
                current = await self.publish(transaction, current)
            if current.version != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The settings version changed.", 412)
            revision = workspace or user
            updates = dict(semantics)
            reset = updates.pop("reset_fields", [])
            changed = revision.document.model_copy(
                update={
                    "settings": merge(reset_overrides(revision.document.settings, reset), updates)
                },
                deep=True,
            )
            replacement = ConfigurationRevision(
                revision.root,
                revision.workspace,
                bytes_digest(serialize_document(changed)),
                changed,
            )
            record = (
                self.record(scope, user, replacement)
                if workspace is not None
                else self.record(None, replacement, None)
            )
            identifier = "settings-write_" + sha256_hex({"path": path, "key": key})
            await self.mutations.prepare(
                identifier,
                revision,
                changed,
                {
                    "resource_kind": "settings",
                    "record": record.model_dump(mode="json"),
                    "expected_version": version,
                    "path": path,
                    "key": key,
                    "request": semantics,
                },
            )
            return await self.mutations.apply(identifier, self.finalize)
