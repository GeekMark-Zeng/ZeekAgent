"""Apply previewed scope moves under the existing maintenance gate and durable file journal."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import JsonValue

from zeekagent.adapters.engines.runtime.execution.internal.application.credential_scope import (
    prepare_credential_copies,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.provider_scope_plan import (
    build_scope_plan,
    replace_credential_references,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.provider_catalog import (
    provider_row,
    publish_provider,
)
from zeekagent.adapters.filesystem.api.atomic_file import (
    bytes_digest,
    read_bytes,
    replace_configuration,
    serialize_document,
)
from zeekagent.adapters.filesystem.api.files import configuration_path
from zeekagent.adapters.storage.api.configuration_batches import (
    ConfigurationBatchFile,
    ConfigurationBatchStore,
)
from zeekagent.adapters.storage.api.provider_scope import ProviderScopeStore
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.provider_migration import (
    ProviderScopeMigration,
    ProviderScopeMigrationResult,
    ProviderScopePreview,
    ProviderScopeTarget,
)
from zeekagent.domain.providers import ProviderFileEntry
from zeekagent.domain.serialization import sha256_hex
from zeekagent.ports.api.provider_identity import activation_digest

if TYPE_CHECKING:
    from zeekagent.adapters.engines.runtime.execution.internal.application.providers import (
        ProviderService,
    )

KIND = "provider_scope_migration"


class ProviderScopeMigrationService:
    def __init__(self, providers: ProviderService) -> None:
        self.providers = providers
        self.database = providers.database
        self.batches = ConfigurationBatchStore(self.database)
        self.store = ProviderScopeStore(self.database)

    async def preview(
        self, identifier: str, request: ProviderScopeTarget, version: int
    ) -> ProviderScopePreview:
        async with self.providers.lock:
            await self.providers._recover()
            resource, entry = await self.providers._get(identifier)
            self.providers._version(resource, version)
            plan = await build_scope_plan(
                self.providers.catalog, resource, entry, request.write_scope
            )
            return plan.preview

    async def recover(self) -> None:
        pending = await self.batches.pending(KIND)
        if not pending:
            return
        async with self.database.maintenance.try_reclaim() as idle:
            if not idle:
                raise self.busy()
            for identifier in pending:
                try:
                    await self._apply(identifier)
                except (ServiceError, OSError) as error:
                    self.providers.diagnostics.append(
                        Diagnostic(
                            code="configuration_recovery_required",
                            message=error.message
                            if isinstance(error, ServiceError)
                            else "A configuration file write is unavailable.",
                            severity="error",
                            details={"operation_id": identifier},
                        )
                    )

    @staticmethod
    def busy() -> ServiceError:
        return ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Scope migration requires an idle service. Finish active work and retry.",
            409,
            retryable=True,
            details={"reason": "migration_service_busy"},
        )

    async def migrate(
        self, identifier: str, request: ProviderScopeMigration, version: int, key: str
    ) -> MutationResult:
        path = f"/api/v1/providers/{identifier}/scope"
        semantics: dict[str, JsonValue] = {
            **request.model_dump(mode="json"),
            "expected_version": version,
        }
        replay = await self.database.replay("POST", path, key, semantics)
        if replay is not None:
            return replay
        operation = "provider-scope_" + sha256_hex({"path": path, "key": key})[:32]
        async with self.database.maintenance.try_reclaim() as idle:
            if not idle:
                raise self.busy()
            async with self.providers.lock:
                replay = await self.database.replay("POST", path, key, semantics)
                if replay is not None:
                    return replay
                previous = await self.batches.get(operation)
                if previous is not None:
                    if previous["payload_json"]["request"] != semantics:
                        raise ServiceError(
                            ErrorCode.IDEMPOTENCY_CONFLICT, "Migration input changed.", 409
                        )
                    return await self._apply(operation)
                await self.providers._recover()
                resource, entry = await self.providers._get(identifier)
                self.providers._version(resource, version)
                plan = await build_scope_plan(
                    self.providers.catalog, resource, entry, request.write_scope
                )
                if plan.preview.digest != request.preview_digest:
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT,
                        "Migration inputs changed. Preview the migration again.",
                        412,
                    )
                if plan.preview.blockers:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Resolve the listed dependencies before migration.",
                        409,
                        details={"dependencies": [item for item in plan.preview.blockers]},
                    )
                if plan.preview.credential_copies and not request.copy_credentials:
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST,
                        "Explicitly confirm copying credentials to the destination scope.",
                        422,
                        details={
                            "credential_copies": [item for item in plan.preview.credential_copies]
                        },
                    )
                copies, replacements = await prepare_credential_copies(
                    self.providers.credentials,
                    plan.credentials,
                    plan.preview.credential_copies,
                    request.write_scope,
                    resource.source.scope_id,
                    operation,
                )
                target = ProviderFileEntry.model_validate(
                    replace_credential_references(
                        plan.target_entry.model_dump(mode="json"), replacements
                    )
                )
                plan.documents[request.write_scope.workspace_id].providers[
                    target.definition.name
                ] = target
                files = []
                for scope, document in plan.documents.items():
                    revision = plan.revisions[scope]
                    content = serialize_document(document)
                    files.append(
                        ConfigurationBatchFile(
                            root=str(revision.root),
                            workspace=scope is not None,
                            path=str(
                                configuration_path(revision.root, workspace=scope is not None)
                            ),
                            base_digest=revision.digest,
                            target_digest=bytes_digest(content),
                            content=content,
                        )
                    )
                payload: dict[str, JsonValue] = {
                    "resource_kind": KIND,
                    "request": semantics,
                    "path": path,
                    "key": key,
                    "source": resource.model_dump(mode="json"),
                    "source_entry": entry.model_dump(mode="json"),
                    "target_entry": target.model_dump(mode="json"),
                    "target_scope": request.write_scope.model_dump(mode="json"),
                    "source_root": str(plan.revisions[resource.source.scope_id].root),
                    "target_root": str(plan.revisions[request.write_scope.workspace_id].root),
                    "sessions": [item for item in plan.sessions],
                    "credentials": [item for item in copies],
                }
                await self.batches.prepare(operation, files, payload)
                return await self._apply(operation)

    async def _apply(self, identifier: str) -> MutationResult:
        try:
            return await self._reconcile(identifier)
        except ServiceError as error:
            raise ServiceError(
                error.code,
                error.message,
                error.status_code,
                retryable=error.retryable,
                details={**error.details, "operation_id": identifier},
            ) from error

    async def _reconcile(self, identifier: str) -> MutationResult:
        row = await self.batches.get(identifier)
        assert row is not None
        if row["state"] == "completed":
            return MutationResult.model_validate(row["result_json"])
        files = await self.batches.files(identifier)
        # Check every participant before the first write; each replacement also uses file CAS.
        for file in files:
            path = configuration_path(Path(file["root"]), workspace=file["workspace"])
            digest = bytes_digest(await asyncio.to_thread(read_bytes, path))
            if digest not in {file["base_digest"], file["target_digest"]}:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "A migration file changed externally. No external edits were overwritten; "
                    "resolve the conflict and retry the same migration.",
                    409,
                    details={"operation_id": identifier, "path": str(path)},
                )
        for file in files:
            write = asyncio.create_task(
                asyncio.to_thread(
                    replace_configuration,
                    Path(file["root"]),
                    workspace=file["workspace"],
                    expected_digest=file["base_digest"],
                    content=file["content"],
                    lock_directory=self.providers.mutations.lock_directory,
                )
            )
            try:
                await asyncio.shield(write)
            except asyncio.CancelledError:
                try:
                    await write
                finally:
                    raise
            except OSError as error:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "Migration progress was saved. Retry this migration to finish reconciliation.",
                    503,
                    retryable=True,
                    details={"operation_id": identifier},
                ) from error
        payload = row["payload_json"]
        async with self.database.transaction() as transaction:
            current = await self.batches.get(identifier)
            assert current is not None
            if current["state"] == "completed":
                return MutationResult.model_validate(current["result_json"])
            source = payload["source"]
            previous = await provider_row(transaction, source["id"])
            if previous is None or previous["version"] != source["version"]:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The source provider changed.", 412)
            await self.store.publish_credentials(transaction, payload["credentials"])
            target = ProviderFileEntry.model_validate(payload["target_entry"])
            scope = payload["target_scope"]["workspace_id"]
            resource = await publish_provider(
                transaction,
                Path(payload["target_root"]),
                scope,
                target,
                activation=activation_digest(target.definition, scope) if target.enabled else None,
            )
            await publish_provider(
                transaction,
                Path(payload["source_root"]),
                source["source"]["scope_id"],
                ProviderFileEntry.model_validate(payload["source_entry"]),
                activation=None,
                deleted=True,
            )
            await self.store.publish_sessions(transaction, payload["sessions"])
            result = MutationResult(
                status_code=200,
                body=ProviderScopeMigrationResult(
                    provider=resource,
                    previous_provider_id=source["id"],
                    updated_session_ids=[item["id"] for item in payload["sessions"]],
                    copied_credential_ids=[
                        item["resource"]["id"] for item in payload["credentials"]
                    ],
                ).model_dump(mode="json"),
                headers={
                    "Location": "/api/v1/providers/" + resource.id,
                    "ETag": f'"{resource.version}"',
                },
            )
            await self.store.save_replay(
                transaction, payload["path"], payload["key"], payload["request"], result
            )
            await self.batches.complete(transaction, identifier, result)
            return result
