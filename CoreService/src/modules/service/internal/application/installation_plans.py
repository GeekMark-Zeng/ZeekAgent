"""Freeze source bytes, targets and dependencies before explicit digest-bound installation."""

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Literal

from pydantic import Field
from sqlalchemy import insert, select

from zeekagent.config import AppSettings
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.configuration import ResourceSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.installations import ImportPlanCreate, InstallationExecute, InstallationPlan
from zeekagent.domain.jobs import JobAccepted
from zeekagent.domain.mcp import McpFileEntry, StdioConnectionConfig
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.domain.skills import SkillDefinition
from zeekagent.modules.capabilities.files.api.package_files import archive_files
from zeekagent.modules.capabilities.files.api.package_sources import capture_source
from zeekagent.modules.capabilities.files.api.skill_files import render_skill
from zeekagent.modules.contracts.api.blob_identity import content_digest as bytes_digest
from zeekagent.modules.contracts.api.packages import PackageDefinition
from zeekagent.modules.execution.api.packages import parse_package
from zeekagent.modules.execution.api.resources import ResourceService
from zeekagent.modules.storage.api.artifact_tables import artifacts
from zeekagent.modules.storage.api.artifacts import ArtifactService
from zeekagent.modules.storage.api.installation_tables import (
    installation_plans,
    plugin_installations,
)
from zeekagent.modules.storage.api.jobs import JobService
from zeekagent.modules.storage.api.operation_tables import retention_pins
from zeekagent.modules.storage.api.transactions import MutationResult, Transaction


class InstallationPayload(StrictModel):
    plan_id: str
    package: PackageDefinition
    target_name: str
    target_root: str
    archive_digest: str
    archive_bytes: int
    git_commit: str | None = None
    environment_id: str | None = None
    prepared: dict[str, str] = Field(default_factory=dict)


class InstallationPlanService:
    def __init__(self, artifacts: ArtifactService, jobs: JobService, settings: AppSettings) -> None:
        self.artifacts, self.jobs, self.settings = artifacts, jobs, settings
        self.database = artifacts.database
        self.lock = asyncio.Lock()

    async def get(self, identifier: str) -> InstallationPlan:
        async with self.database.engine.connect() as connection:
            value = await connection.scalar(
                select(installation_plans.c.snapshot_json).where(
                    installation_plans.c.id == identifier
                )
            )
        if value is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Installation plan not found.", 404)
        return InstallationPlan.model_validate(value)

    async def create(
        self, kind: Literal["skill", "plugin"], request: ImportPlanCreate, key: str
    ) -> MutationResult:
        path = f"/api/v1/{'skills' if kind == 'skill' else 'plugins'}/import-plans"
        semantics = request.model_dump(mode="json")
        async with self.lock:
            replay = await self.database.replay("POST", path, key, semantics)
            if replay is not None:
                return replay
            workspace_id = request.write_scope.workspace_id
            workspace = (
                await ResourceService(self.database).get_workspace(workspace_id)
                if workspace_id
                else None
            )

            async def artifact_reader(identifier: str) -> bytes:
                return (await self.artifacts.content(identifier))[1]

            captured = await capture_source(
                request.source_ref,
                self.settings.installations,
                self.settings.data_dir / "package-staging",
                artifact_reader,
            )
            package, files = await asyncio.to_thread(
                parse_package,
                captured.files,
                kind,
                self.settings.installations,
                executable_paths=captured.executable_paths,
            )
            identifier, scope_key = new_id("install"), workspace_id or "user"
            root = (
                Path(workspace.root_path) / ".zeek" / "skills"
                if workspace
                else self.settings.data_dir / "skills"
            )
            if kind == "plugin":
                root = self.settings.data_dir / "plugins" / scope_key
            name = package.name
            diagnostics = []
            async with self.database.engine.connect() as connection:
                existing = (
                    await connection.scalar(
                        select(plugin_installations.c.id).where(
                            plugin_installations.c.scope_key == scope_key,
                            plugin_installations.c.name == name,
                            plugin_installations.c.deleted.is_(False),
                        )
                    )
                    if kind == "plugin"
                    else None
                )
            if existing is not None or await asyncio.to_thread((root / name).exists):
                if request.conflict_policy == "reject":
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The installation name or target already exists.",
                        409,
                    )
                name = package.name[:48] + "-" + identifier[-8:]
                diagnostics.append(
                    Diagnostic(
                        code="installation_renamed",
                        severity="info",
                        message="The import uses a distinct target name.",
                        details={"source_name": package.name, "target_name": name},
                    )
                )
                if kind == "skill":
                    definition = SkillDefinition.model_validate(
                        package.components[0].definition
                    ).model_copy(update={"name": name})
                    files["SKILL.md"] = render_skill(definition)
                    package, files = await asyncio.to_thread(
                        parse_package,
                        files,
                        kind,
                        self.settings.installations,
                        executable_paths=set(package.executable_paths),
                    )
            target = root / (name + "-" + identifier[-8:] if kind == "plugin" else name)
            archive = await asyncio.to_thread(archive_files, files, set(package.executable_paths))
            digest = await asyncio.to_thread(self.artifacts.blobs.put, archive)
            payload = InstallationPayload(
                plan_id=identifier,
                package=package,
                target_name=name,
                target_root=str(target),
                archive_digest=digest,
                archive_bytes=len(archive),
                git_commit=captured.git_commit,
            )
            now = utc_now()
            components = [
                ResourceSource(
                    scope="plugin"
                    if kind == "plugin"
                    else "workspace_zeek"
                    if workspace
                    else "user_zeek",
                    scope_id=workspace_id,
                    path=str(target / component.path),
                    qualified_name=f"plugin:{scope_key}:{name}/" + component.name
                    if kind == "plugin"
                    else (f"workspace:{workspace_id}:" if workspace else "user:") + name,
                    writable=kind == "skill",
                    digest=bytes_digest(files[component.path])
                    if component.kind == "skill"
                    else content_digest(component.definition),
                )
                for component in package.components
            ]
            needs_python = bool(package.requirements.packages)
            for component in package.components:
                if component.kind == "mcp":
                    mcp_connection = McpFileEntry.model_validate(component.definition).connection
                    needs_python |= isinstance(
                        mcp_connection, StdioConnectionConfig
                    ) and mcp_connection.command in {"python", "python3", "${PLUGIN_PYTHON}"}
            plan = InstallationPlan(
                id=identifier,
                created_at=now,
                updated_at=now,
                kind=kind,
                source_ref=request.source_ref,
                digest=content_digest(
                    {
                        "payload": payload.model_dump(mode="json"),
                        "write_scope": request.write_scope.model_dump(mode="json"),
                    }
                ),
                write_scope=request.write_scope,
                components=components,
                dependencies=(
                    ["Python 3.12 in a dedicated dependency environment"] if needs_python else []
                )
                + (
                    ["Package index: " + package.requirements.index_url]
                    if package.requirements.packages
                    else []
                )
                + [
                    f"{item.name}=={item.version} "
                    + " ".join("--hash=sha256:" + digest for digest in item.sha256)
                    for item in package.requirements.packages
                ],
                permissions=package.permissions,
                diagnostics=diagnostics,
                expires_at=now + timedelta(seconds=self.settings.installations.plan_ttl_seconds),
                status="ready",
                archive_artifact_id="artifact_" + identifier,
            )

            async def publish(transaction: Transaction) -> MutationResult:
                archive_artifact = Artifact(
                    id="artifact_" + identifier,
                    created_at=now,
                    updated_at=now,
                    digest=digest,
                    byte_length=len(archive),
                    media_type="application/zip",
                    filename=name + ".zip",
                    status="ready",
                    content_url=f"/api/v1/artifacts/artifact_{identifier}/content",
                    origin={"kind": "installation_plan", "plan_id": identifier},
                )
                await transaction.connection.execute(
                    insert(artifacts).values(
                        id=archive_artifact.id,
                        snapshot_json=archive_artifact.model_dump(mode="json"),
                    )
                )
                await transaction.connection.execute(
                    insert(retention_pins).values(
                        target_kind="artifact",
                        target_id=archive_artifact.id,
                        owner_kind="installation_plan",
                        owner_id=identifier,
                        reason="Frozen package installation bytes",
                    )
                )
                await transaction.connection.execute(
                    insert(installation_plans).values(
                        id=identifier,
                        version=1,
                        created_at=now.isoformat(),
                        updated_at=now.isoformat(),
                        kind=kind,
                        scope_key=scope_key,
                        target_name=name,
                        target_root=str(target),
                        status="ready",
                        snapshot_json=plan.model_dump(mode="json"),
                        payload_json=payload.model_dump(mode="json"),
                    )
                )
                await self.event(transaction, plan)
                return MutationResult(
                    status_code=201,
                    body=plan.model_dump(mode="json"),
                    headers={"ETag": '"1"', "Location": f"/api/v1/installation-plans/{identifier}"},
                )

            return await self.database.mutate("POST", path, key, semantics, publish)

    async def execute(
        self, identifier: str, request: InstallationExecute, version: int, key: str
    ) -> MutationResult:
        if request.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match must match expected_version.", 422
            )

        async def accept(transaction: Transaction) -> MutationResult:
            row = (
                (
                    await transaction.connection.execute(
                        select(installation_plans).where(installation_plans.c.id == identifier)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "Installation plan not found.", 404
                )
            plan = InstallationPlan.model_validate(row["snapshot_json"])
            if request.plan_digest != plan.digest:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The approved plan digest differs from the frozen plan.",
                    409,
                )
            if version != plan.version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The installation plan version changed.", 412
                )
            if plan.job_id is not None:
                return MutationResult(
                    status_code=202,
                    body=JobAccepted(
                        job_id=plan.job_id,
                        status="queued",
                        links={"job": f"/api/v1/jobs/{plan.job_id}"},
                    ).model_dump(mode="json"),
                )
            if utc_now() >= plan.expires_at:
                raise ServiceError(ErrorCode.PREVIEW_EXPIRED, "The installation plan expired.", 410)
            from zeekagent.modules.storage.api.installation_jobs import require_installation_claim

            await require_installation_claim(transaction, identifier)
            accepted = await self.jobs.enqueue_in_transaction(
                transaction,
                "installation",
                {"plan_id": identifier, "approved_digest": plan.digest},
                recovery_policy="restart",
            )
            updated = plan.model_copy(
                update={
                    "version": plan.version + 1,
                    "updated_at": utc_now(),
                    "status": "executing",
                    "job_id": accepted.body["job_id"],
                }
            )
            await transaction.update_versioned(
                installation_plans,
                identifier,
                plan.version,
                {
                    "status": "executing",
                    "job_id": updated.job_id,
                    "updated_at": updated.updated_at.isoformat(),
                    "snapshot_json": updated.model_dump(mode="json"),
                },
            )
            await self.event(transaction, updated)
            return accepted

        return await self.database.mutate(
            "POST",
            f"/api/v1/installation-plans/{identifier}/execute",
            key,
            request.model_dump(mode="json"),
            accept,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def event(self, transaction: Transaction, plan: InstallationPlan) -> None:
        await transaction.append_event(
            EventDraft(
                type="configuration.changed",
                payload={
                    "resource_id": plan.id,
                    "resource_kind": "installation_plan",
                    "version": plan.version,
                    "config_digest": plan.digest,
                },
            )
        )
