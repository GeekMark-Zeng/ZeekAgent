"""Freeze bounded workspace data and declarative sources into a portable archive job."""

import asyncio
from functools import partial
from pathlib import Path

from sqlalchemy import insert, select

from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.engines.langgraph.memory.api.memories import MemoryService
from zeekagent.adapters.engines.runtime.agent.api.agents import AgentService
from zeekagent.adapters.engines.runtime.agent.api.workflows import WorkflowService
from zeekagent.adapters.engines.runtime.execution.api.skills import SkillService
from zeekagent.adapters.filesystem.api.files import load_document
from zeekagent.adapters.filesystem.api.package_files import (
    PackageFiles,
    archive_files,
    read_directory,
)
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.artifact_tables import artifacts
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.conversation_tables import (
    session_messages,
    sessions,
    turns,
    workspaces,
)
from zeekagent.adapters.storage.api.export_capture import BoundedReader, capture_export
from zeekagent.adapters.storage.api.jobs import JobLease, JobService
from zeekagent.adapters.storage.api.memory_tables import memory_catalog
from zeekagent.adapters.storage.api.operation_tables import retention_pins
from zeekagent.adapters.storage.api.resource_records import workspace_record
from zeekagent.adapters.storage.api.resource_tables import resource_catalog
from zeekagent.adapters.storage.api.run_tables import runs
from zeekagent.adapters.storage.api.transactions import MutationResult, Transaction
from zeekagent.config import AppSettings
from zeekagent.domain.agents import Agent
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.exports import ExportOptions
from zeekagent.domain.jobs import WorkspaceExportJobResult
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.resources import Turn
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import new_id, sha256_hex, utc_now
from zeekagent.domain.skills import Skill
from zeekagent.domain.workflows import WorkflowDocument
from zeekagent.domain.workspace_transfer import (
    PortableAgent,
    PortableConversation,
    PortableFile,
    PortableMessageLink,
    PortableSkill,
    PortableWorkflow,
    WorkspaceBundle,
    WorkspaceExport,
    WorkspaceExportPayload,
)
from zeekagent.ports.api.blob_identity import content_digest


class WorkspaceExportService:
    def __init__(
        self,
        jobs: JobService,
        artifacts: ArtifactService,
        memories: MemoryService,
        agents: AgentService,
        skills: SkillService,
        workflows: WorkflowService,
        settings: AppSettings,
    ) -> None:
        self.jobs, self.artifacts, self.memories = jobs, artifacts, memories
        self.agents, self.skills, self.workflows = agents, skills, workflows
        self.database, self.settings = jobs.database, settings

    async def accept(self, identifier: str, request: WorkspaceExport, key: str) -> MutationResult:
        path = f"/api/v1/workspaces/{identifier}/exports"
        semantics = request.model_dump(mode="json")
        replay = await self.database.replay("POST", path, key, semantics)
        if replay is not None:
            return replay
        for selection, catalog in (
            ("agents", self.agents.catalog),
            ("skills", self.skills.catalog),
            ("workflows", self.workflows.catalog),
        ):
            if selection in request.selection:
                await catalog.refresh(identifier)
        memories = []
        memory_bytes = 0
        if "memories" in request.selection:
            async with self.database.engine.connect() as connection:
                ids = list(
                    (
                        await connection.execute(
                            select(memory_catalog.c.id)
                            .where(
                                memory_catalog.c.scope == "workspace",
                                memory_catalog.c.scope_id == identifier,
                                memory_catalog.c.deleted.is_(False),
                            )
                            .order_by(memory_catalog.c.id)
                        )
                    ).scalars()
                )
            for memory_id in ids:
                memory = await self.memories.get(memory_id)
                memory_bytes += len(memory.model_dump_json().encode("utf-8"))
                if memory_bytes > self.settings.exports.max_bytes:
                    raise ServiceError(
                        ErrorCode.PAYLOAD_TOO_LARGE,
                        "Selected memories exceed the export limit.",
                        413,
                    )
                memories.append(memory)
        limits = self.settings.installations.model_copy(
            update={
                "max_file_bytes": self.settings.exports.max_bytes,
                "max_package_bytes": self.settings.exports.max_bytes,
                "max_archive_bytes": self.settings.exports.max_bytes,
            }
        )

        async def capture(transaction: Transaction) -> MutationResult:
            raw = (
                (
                    await transaction.connection.execute(
                        select(workspaces).where(workspaces.c.id == identifier)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if raw is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace not found.", 404)
            document = WorkspaceBundle(
                captured_at=utc_now(),
                workspace=workspace_record(raw),
                selection=request.selection,
                memories=memories,
            )
            files = PackageFiles(limits)
            remaining = limits.max_package_bytes - len(document.model_dump_json().encode("utf-8"))
            executable: set[str] = set()
            if "configuration" in request.selection:
                configuration = await load_document(Path(raw["canonical_root"]), workspace=True)
                for provider_entry in configuration.providers.values():
                    provider_entry.id = None
                    provider_entry.enabled = False
                    provider_entry.definition.credential_ref = None
                    if provider_entry.definition.embedding_profile is not None:
                        provider_entry.definition.embedding_profile.credential_ref = None
                document.configuration = configuration.model_dump(mode="json")
                document.diagnostics.append(
                    Diagnostic(
                        code="portable_provider_credentials_removed",
                        severity="info",
                        message=(
                            "Provider credentials and activation are excluded; "
                            "configure them at the destination."
                        ),
                    )
                )
            for memory in memories:
                version = await transaction.connection.scalar(
                    select(memory_catalog.c.version).where(
                        memory_catalog.c.id == memory.id, memory_catalog.c.deleted.is_(False)
                    )
                )
                if version != memory.version:
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT,
                        "Memory changed during workspace capture; retry the export.",
                        412,
                    )
            if "sessions" in request.selection:
                ids = list(
                    (
                        await transaction.connection.execute(
                            select(sessions.c.id)
                            .where(sessions.c.workspace_id == identifier)
                            .order_by(sessions.c.created_at, sessions.c.id)
                        )
                    ).scalars()
                )
                attachments: dict[str, Artifact] = {}
                for session_id in ids:
                    conversation, selected, _ = await capture_export(
                        transaction,
                        session_id,
                        ExportOptions(
                            format="json",
                            include_subagent_details=True,
                            include_images=True,
                            include_artifacts=True,
                        ),
                        remaining,
                    )
                    remaining -= len(conversation.model_dump_json().encode("utf-8"))
                    if remaining < 0:
                        raise ServiceError(
                            ErrorCode.PAYLOAD_TOO_LARGE,
                            "Selected conversations exceed the export limit.",
                            413,
                        )
                    portable = PortableConversation.model_validate(
                        conversation.model_dump(mode="json")
                    )
                    turn_rows = (
                        await transaction.connection.execute(
                            select(turns)
                            .where(turns.c.session_id == session_id)
                            .order_by(turns.c.ordinal)
                        )
                    ).mappings()
                    portable.turns = [
                        Turn(
                            **{
                                name: row[name]
                                for name in (
                                    "id",
                                    "version",
                                    "created_at",
                                    "updated_at",
                                    "session_id",
                                    "ordinal",
                                    "status",
                                    "effective_run_id",
                                )
                            },
                            input=row["input_json"],
                        )
                        for row in turn_rows
                    ]
                    portable.runs = [
                        Run.model_validate(value)
                        for value in await reader_for_runs(transaction, session_id, remaining)
                    ]
                    portable.links = [
                        PortableMessageLink(
                            message_id=row["message_id"],
                            context_epoch=row["context_epoch"],
                        )
                        for row in (
                            await transaction.connection.execute(
                                select(session_messages)
                                .where(session_messages.c.session_id == session_id)
                                .order_by(session_messages.c.ordinal)
                            )
                        ).mappings()
                    ]
                    remaining -= len(portable.model_dump_json().encode("utf-8")) - len(
                        conversation.model_dump_json().encode("utf-8")
                    )
                    if remaining < 0:
                        raise ServiceError(
                            ErrorCode.PAYLOAD_TOO_LARGE,
                            "The portable history exceeds the export limit.",
                            413,
                        )
                    document.sessions.append(portable)
                    attachments.update({artifact.id: artifact for artifact in selected})
                document.artifacts = list(attachments.values())
                for artifact in document.artifacts:
                    name = "artifacts/" + artifact.digest[7:]
                    if name not in files.files:
                        if artifact.byte_length > limits.max_package_bytes - files.total:
                            raise ServiceError(
                                ErrorCode.PAYLOAD_TOO_LARGE,
                                "Selected attachments exceed the export limit.",
                                413,
                            )
                        data = await asyncio.to_thread(
                            self.artifacts.blobs.read, artifact.digest, artifact.byte_length
                        )
                        files.add(name, data)
            kinds = {"agents": "agent", "skills": "skill", "workflows": "workflow"}
            selected_kinds = [
                kind for selection, kind in kinds.items() if selection in request.selection
            ]
            reader = BoundedReader(transaction, limits.max_package_bytes)
            values = await reader.rows(
                select(resource_catalog.c.snapshot_json)
                .where(
                    resource_catalog.c.workspace_id == identifier,
                    resource_catalog.c.kind.in_(selected_kinds),
                    resource_catalog.c.deleted.is_(False),
                )
                .order_by(resource_catalog.c.kind, resource_catalog.c.id)
            )
            for value in values:
                if "node_types" in value:
                    entry = await transaction.connection.scalar(
                        select(resource_catalog.c.entry_json).where(
                            resource_catalog.c.id == value["id"]
                        )
                    )
                    document.workflows.append(
                        PortableWorkflow(
                            source_id=value["id"],
                            qualified_name=value["source"]["qualified_name"],
                            document=WorkflowDocument.model_validate(entry),
                        )
                    )
                elif "resource_paths" in value:
                    skill = Skill.model_validate(value)
                    if skill.source.path is None:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_UNAVAILABLE,
                            "The selected skill has no portable source.",
                            503,
                        )
                    control = CaptureControl(limits.source_timeout_seconds)
                    modes: set[str] = set()
                    contents = await owned_thread(
                        partial(
                            read_directory,
                            Path(skill.source.path).parent,
                            limits,
                            control,
                            executable_paths=modes,
                        ),
                        control,
                    )
                    if content_digest(contents.get("SKILL.md", b"")) != skill.source.digest:
                        raise ServiceError(
                            ErrorCode.VERSION_CONFLICT,
                            "The skill source changed during workspace capture.",
                            412,
                        )
                    prefix = "skills/" + sha256_hex(skill.id) + "/"
                    descriptors = []
                    for name, data in sorted(contents.items()):
                        target = prefix + name
                        files.add(target, data)
                        if name in modes:
                            executable.add(target)
                        descriptors.append(
                            PortableFile(
                                path=target,
                                digest=content_digest(data),
                                byte_length=len(data),
                                executable=name in modes,
                            )
                        )
                    document.skills.append(
                        PortableSkill(
                            source_id=skill.id,
                            qualified_name=skill.source.qualified_name,
                            definition=skill.definition,
                            enabled=skill.enabled,
                            files=descriptors,
                        )
                    )
                else:
                    agent = Agent.model_validate(value)
                    document.agents.append(
                        PortableAgent(
                            source_id=agent.id,
                            qualified_name=agent.source.qualified_name,
                            definition=agent.definition,
                            enabled=agent.enabled,
                        )
                    )
            files.add("workspace.json", document.model_dump_json().encode("utf-8"))
            descriptors = []
            for name, data in sorted(files.files.items()):
                digest = await asyncio.to_thread(self.artifacts.blobs.put, data)
                descriptors.append(
                    PortableFile(
                        path=name,
                        digest=digest,
                        byte_length=len(data),
                        executable=name in executable,
                    )
                )
            payload = WorkspaceExportPayload(
                workspace_id=identifier,
                manifest_artifact_id=new_id("artifact"),
                artifact_id=new_id("artifact"),
                files=descriptors,
            )
            accepted = await self.jobs.enqueue_in_transaction(
                transaction,
                "workspace_export",
                payload.model_dump(mode="json"),
                recovery_policy="restart",
            )
            now = utc_now()
            for entry in descriptors:
                artifact_id = (
                    payload.manifest_artifact_id
                    if entry.path == "workspace.json"
                    else new_id("artifact")
                )
                artifact = Artifact(
                    id=artifact_id,
                    created_at=now,
                    updated_at=now,
                    digest=entry.digest,
                    byte_length=entry.byte_length,
                    media_type="application/octet-stream",
                    filename=entry.path.rsplit("/", 1)[-1],
                    status="ready",
                    content_url=f"/api/v1/artifacts/{artifact_id}/content",
                    origin={
                        "kind": "workspace_export_input",
                        "job_id": accepted.body["job_id"],
                        "workspace_id": identifier,
                    },
                )
                await transaction.connection.execute(
                    insert(artifacts).values(
                        id=artifact_id, snapshot_json=artifact.model_dump(mode="json")
                    )
                )
                await transaction.connection.execute(
                    insert(retention_pins).values(
                        target_kind="artifact",
                        target_id=artifact_id,
                        owner_kind="job",
                        owner_id=accepted.body["job_id"],
                        reason="Frozen workspace export input",
                    )
                )
            return accepted

        return await self.database.mutate("POST", path, key, semantics, capture)

    async def execute(self, lease: JobLease) -> WorkspaceExportJobResult:
        payload = WorkspaceExportPayload.model_validate(lease.payload)
        files = {}
        total = 0
        for entry in payload.files:
            total += entry.byte_length
            if total > self.settings.exports.max_bytes:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE, "The workspace export is too large.", 413
                )
            files[entry.path] = await asyncio.to_thread(
                self.artifacts.blobs.read, entry.digest, entry.byte_length
            )
        data = await asyncio.to_thread(
            archive_files, files, {entry.path for entry in payload.files if entry.executable}
        )
        if len(data) > self.settings.exports.max_bytes:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE, "The workspace archive is too large.", 413
            )
        artifact = await self.artifacts.publish_generated(
            payload.artifact_id, lease.job.id, None, data, "application/zip", "workspace.zip"
        )
        return WorkspaceExportJobResult(artifact_id=artifact.id)


async def reader_for_runs(
    transaction: Transaction, session_id: str, max_bytes: int
) -> list[object]:
    return await BoundedReader(transaction, max_bytes).rows(
        select(runs.c.snapshot_json)
        .where(runs.c.session_id == session_id)
        .order_by(runs.c.created_at)
    )
