"""Accept frozen workspace imports and resume deterministic data and declaration steps."""

import asyncio
from pathlib import Path

from sqlalchemy import insert, select

from zeekagent.application.import_declarations import ImportDeclarations
from zeekagent.application.import_memories import import_memories
from zeekagent.application.jobs import JobLease
from zeekagent.application.resources import ResourceService
from zeekagent.application.workspace_export import WorkspaceExportService
from zeekagent.application.workspace_files import WorkspaceFileService
from zeekagent.configuration.atomic_file import read_revision
from zeekagent.configuration.files import ConfigurationDocument
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationSettings
from zeekagent.domain.jobs import JobResult, WorkspaceImportJobResult
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.workspace_transfer import (
    WorkspaceBundle,
    WorkspaceImport,
    WorkspaceImportPayload,
)
from zeekagent.integrations.git_mutations import plain_root
from zeekagent.integrations.package_files import archive_files, read_archive
from zeekagent.integrations.package_sources import capture_source
from zeekagent.integrations.workspace_bundle import read_bundle
from zeekagent.persistence.artifact_tables import artifacts
from zeekagent.persistence.conversation_tables import workspaces
from zeekagent.persistence.import_history import imported_id, publish_history
from zeekagent.persistence.operation_tables import retention_pins
from zeekagent.persistence.transactions import MutationResult, Transaction


class WorkspaceImportService:
    def __init__(self, exports: WorkspaceExportService, copies: WorkspaceFileService) -> None:
        self.exports, self.copies = exports, copies
        self.jobs, self.artifacts, self.settings = exports.jobs, exports.artifacts, exports.settings
        self.database = self.jobs.database
        self.declarations = ImportDeclarations(exports.agents, exports.skills, exports.workflows)

    def limits(self) -> InstallationSettings:
        return self.settings.installations.model_copy(
            update={
                "max_file_bytes": self.settings.exports.max_bytes,
                "max_package_bytes": self.settings.exports.max_bytes,
                "max_archive_bytes": self.settings.exports.max_bytes,
            }
        )

    async def accept(self, workspace_id: str, request: WorkspaceImport, key: str) -> MutationResult:
        path = f"/api/v1/workspaces/{workspace_id}/imports"
        semantics = request.model_dump(mode="json")
        replay = await self.database.replay("POST", path, key, semantics)
        if replay is not None:
            return replay
        workspace = await ResourceService(self.database).get_workspace(workspace_id)

        async def read_artifact(identifier: str) -> bytes:
            return (await self.artifacts.content(identifier))[1]

        captured = await capture_source(
            request.source_ref,
            self.limits(),
            self.settings.data_dir / "package-staging",
            read_artifact,
        )
        bundle = await asyncio.to_thread(read_bundle, captured.files, captured.executable_paths)
        if not set(request.selection) <= set(bundle.selection):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "The archive does not contain every selected category.",
                422,
            )
        transfer_id = new_id("transfer")
        names: dict[str, str] = {}
        for category, catalog, incoming in (
            ("skills", self.exports.skills.catalog, bundle.skills),
            ("agents", self.exports.agents.catalog, bundle.agents),
            ("workflows", self.exports.workflows.catalog, bundle.workflows),
        ):
            if category not in request.selection:
                continue
            available = await catalog.available(workspace_id)
            existing = {
                item.definition.name
                if hasattr(item, "definition")
                else item.source.qualified_name.rsplit(":", 1)[-1]
                for item in available
                if item.source.scope_id == workspace_id and item.source.scope != "plugin"
            }
            for item in incoming:
                name = item.definition.name if hasattr(item, "definition") else item.document.id
                proposed = name
                if proposed in existing:
                    if request.conflict_policy == "reject":
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "An imported declaration name already exists.",
                            409,
                            details={"category": category, "name": name},
                        )
                    proposed = (
                        name[:42].rstrip("-")
                        + "-import-"
                        + imported_id(transfer_id, "name", item.source_id)[-8:]
                    )
                if proposed in existing:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "The generated import name is occupied.", 409
                    )
                existing.add(proposed)
                names[item.source_id] = proposed
        if "sessions" in request.selection:
            for conversation in bundle.sessions:
                names[conversation.session.id] = conversation.session.title
        identity = await asyncio.to_thread(plain_root, Path(workspace.root_path))
        archive = await asyncio.to_thread(archive_files, captured.files, captured.executable_paths)
        if len(archive) > self.settings.exports.max_bytes:
            raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "The import archive is too large.", 413)
        digest = await asyncio.to_thread(self.artifacts.blobs.put, archive)
        payload = WorkspaceImportPayload(
            transfer_id=transfer_id,
            workspace_id=workspace_id,
            root=workspace.root_path,
            device=identity.st_dev,
            inode=identity.st_ino,
            archive_id=new_id("artifact"),
            archive_digest=digest,
            archive_bytes=len(archive),
            selection=request.selection,
            names=names,
        )
        if "configuration" in request.selection and bundle.configuration is not None:
            revision = await asyncio.to_thread(
                read_revision, Path(workspace.root_path), workspace=True
            )
            incoming_configuration = ConfigurationDocument.model_validate(bundle.configuration)
            incoming_configuration.settings.pop("permissions", None)
            if "model_ref" in incoming_configuration.settings:
                incoming_configuration.settings["model_ref"] = None
            selected_agent = incoming_configuration.settings.get("default_agent")
            for candidate in bundle.agents:
                if candidate.source_id in names and selected_agent in {
                    candidate.source_id,
                    candidate.qualified_name,
                    candidate.definition.name,
                }:
                    incoming_configuration.settings["default_agent"] = names[candidate.source_id]
                    break
            for provider in incoming_configuration.providers.values():
                provider.id, provider.enabled, provider.definition.credential_ref = (
                    None,
                    False,
                    None,
                )
                if provider.definition.embedding_profile:
                    provider.definition.embedding_profile.credential_ref = None
            merged = revision.document.model_copy(deep=True)
            for field in ("settings", "providers"):
                target = getattr(merged, field)
                for name, value in getattr(incoming_configuration, field).items():
                    if name in target and target[name] != value:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "Configuration keys cannot be renamed; "
                            "resolve conflicting values before importing.",
                            409,
                            details={"field": field, "name": name},
                        )
                    target[name] = value
            payload.configuration_base_digest = revision.digest
            payload.configuration = merged.model_dump(mode="json")

        async def enqueue(transaction: Transaction) -> MutationResult:
            registered = (
                (
                    await transaction.connection.execute(
                        select(workspaces).where(workspaces.c.id == workspace_id)
                    )
                )
                .mappings()
                .one()
            )
            if registered["root_identity"] != {"device": payload.device, "inode": payload.inode}:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The destination workspace directory changed.", 412
                )
            accepted = await self.jobs.enqueue_in_transaction(
                transaction,
                "workspace_import",
                payload.model_dump(mode="json"),
                recovery_policy="restart",
            )
            now = utc_now()
            artifact = Artifact(
                id=payload.archive_id,
                created_at=now,
                updated_at=now,
                digest=digest,
                byte_length=len(archive),
                media_type="application/zip",
                filename="import-source.zip",
                status="ready",
                content_url=f"/api/v1/artifacts/{payload.archive_id}/content",
                origin={
                    "kind": "workspace_import_input",
                    "workspace_id": workspace_id,
                    "job_id": accepted.body["job_id"],
                },
            )
            await transaction.connection.execute(
                insert(artifacts).values(
                    id=artifact.id, snapshot_json=artifact.model_dump(mode="json")
                )
            )
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="artifact",
                    target_id=artifact.id,
                    owner_kind="job",
                    owner_id=accepted.body["job_id"],
                    reason="Frozen workspace import source",
                )
            )
            return accepted

        return await self.database.mutate("POST", path, key, semantics, enqueue)

    async def source(
        self, payload: WorkspaceImportPayload
    ) -> tuple[WorkspaceBundle, dict[str, bytes]]:
        identity = await asyncio.to_thread(plain_root, Path(payload.root))
        if (identity.st_dev, identity.st_ino) != (payload.device, payload.inode):
            raise ServiceError(ErrorCode.VERSION_CONFLICT, "The import destination changed.", 412)
        data = await asyncio.to_thread(
            self.artifacts.blobs.read, payload.archive_digest, payload.archive_bytes
        )
        modes: set[str] = set()
        files = await asyncio.to_thread(read_archive, data, self.limits(), executable_paths=modes)
        bundle = await asyncio.to_thread(read_bundle, files, modes)
        return bundle, files

    async def execute(self, lease: JobLease) -> WorkspaceImportJobResult:
        payload = WorkspaceImportPayload.model_validate(lease.payload)
        bundle, files = await self.source(payload)
        counts = await self.declarations.apply(payload, bundle, files)
        if "memories" in payload.selection:
            counts["memories"] = await import_memories(self.exports.memories, payload, bundle)
        if "sessions" in payload.selection:
            for artifact in bundle.artifacts:
                await asyncio.to_thread(
                    self.artifacts.blobs.put, files["artifacts/" + artifact.digest[7:]]
                )
            counts["sessions"] = len(bundle.sessions)
        return WorkspaceImportJobResult(
            workspace_id=payload.workspace_id,
            imported_counts=counts,
            diagnostics=[
                Diagnostic(
                    code="portable_history_imported",
                    severity="info",
                    message="Imported declarations require activation; history has new identities "
                    "and no executable checkpoints. "
                    "Original public operation records remain in the retained source archive.",
                    details={"archive_artifact_id": payload.archive_id},
                )
            ],
        )

    async def publish(self, transaction: Transaction, lease: JobLease, result: JobResult) -> None:
        payload = WorkspaceImportPayload.model_validate(lease.payload)
        if "sessions" not in payload.selection:
            return
        bundle, _ = await self.source(payload)
        now = utc_now()
        for original in bundle.artifacts:
            identifier = imported_id(payload.transfer_id, "artifact", original.id)
            artifact = original.model_copy(
                update={
                    "id": identifier,
                    "version": 1,
                    "updated_at": now,
                    "content_url": f"/api/v1/artifacts/{identifier}/content",
                    "origin": {
                        "kind": "workspace_import",
                        "job_id": lease.job.id,
                        "workspace_id": payload.workspace_id,
                        "source_artifact_id": original.id,
                    },
                }
            )
            await transaction.connection.execute(
                insert(artifacts).values(
                    id=identifier, snapshot_json=artifact.model_dump(mode="json")
                )
            )
            await transaction.connection.execute(
                insert(retention_pins).values(
                    target_kind="artifact",
                    target_id=identifier,
                    owner_kind="job",
                    owner_id=lease.job.id,
                    reason="Imported conversation artifact",
                )
            )
        for conversation in bundle.sessions:
            conversation.session.title = payload.names[conversation.session.id]
        await publish_history(
            transaction,
            bundle,
            payload.workspace_id,
            payload.transfer_id,
            payload.archive_id,
            self.copies.allocate,
        )
