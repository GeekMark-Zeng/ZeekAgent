"""Prepare reviewed installations and publish complete resources with the job result."""

import asyncio
from pathlib import Path

from sqlalchemy import select, update

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationPlan
from zeekagent.domain.jobs import InstallationJobResult, JobResult
from zeekagent.domain.mcp import McpFileEntry, StdioConnectionConfig
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.modules.capabilities.files.api.package_files import read_archive, read_directory
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.processes.api.package_installation import (
    prepare_content,
    prepare_environment,
    publish_content,
)
from zeekagent.modules.service.internal.application.installation_plans import (
    InstallationPayload,
    InstallationPlanService,
)
from zeekagent.modules.service.internal.application.package_components import (
    plugin_identity,
    publish_components,
    skill_source,
)
from zeekagent.modules.storage.api.installation_tables import installation_plans
from zeekagent.modules.storage.api.jobs import JobLease, job_row
from zeekagent.modules.storage.api.transactions import Transaction


class InstallationWorker:
    def __init__(self, plans: InstallationPlanService) -> None:
        self.plans = plans

    async def load(self, lease: JobLease) -> tuple[InstallationPlan, InstallationPayload]:
        async with self.plans.database.engine.connect() as connection:
            row = (
                (
                    await connection.execute(
                        select(installation_plans).where(
                            installation_plans.c.id == lease.payload["plan_id"]
                        )
                    )
                )
                .mappings()
                .one()
            )
        plan = InstallationPlan.model_validate(row["snapshot_json"])
        if plan.job_id != lease.job.id or plan.digest != lease.payload.get("approved_digest"):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "This job has no matching approved installation plan.",
                403,
            )
        return plan, InstallationPayload.model_validate(row["payload_json"])

    async def files(self, payload: InstallationPayload) -> dict[str, bytes]:
        data = await asyncio.to_thread(
            self.plans.artifacts.blobs.read, payload.archive_digest, payload.archive_bytes
        )
        return await asyncio.to_thread(read_archive, data, self.plans.settings.installations)

    async def execute(self, lease: JobLease) -> InstallationJobResult:
        plan, payload = await self.load(lease)
        files = await self.files(payload)
        target = Path(payload.target_root)
        if not payload.prepared:
            task = asyncio.create_task(
                asyncio.to_thread(
                    prepare_content,
                    target,
                    plan.id,
                    files,
                    set(payload.package.executable_paths),
                    self.plans.settings.installations,
                )
            )
            try:
                payload.prepared = await asyncio.shield(task)
            except BaseException:
                try:
                    await task
                except BaseException:
                    pass
                raise
            needs_python = bool(payload.package.requirements.packages)
            for component in payload.package.components:
                if component.kind == "mcp":
                    connection = McpFileEntry.model_validate(component.definition).connection
                    needs_python |= isinstance(
                        connection, StdioConnectionConfig
                    ) and connection.command in {"python", "python3", "${PLUGIN_PYTHON}"}
            if needs_python:
                payload.environment_id = new_id("environment")
                environment = self.plans.settings.data_dir / "environments" / payload.environment_id
                await prepare_environment(
                    environment, payload.package, self.plans.settings.installations
                )
                payload.prepared["environment"] = str(environment)
            async with self.plans.database.transaction() as transaction:
                current = await job_row(transaction, lease.job.id)
                if current["worker_token"] != lease.token or current["status"] != "running":
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The installation worker lost its lease.",
                        409,
                    )
                await transaction.connection.execute(
                    update(installation_plans)
                    .where(installation_plans.c.id == plan.id)
                    .values(payload_json=payload.model_dump(mode="json"))
                )
        root = Path(payload.prepared["content"])
        if not await asyncio.to_thread(root.exists):
            root = target
        observed = await asyncio.to_thread(
            read_directory,
            root,
            self.plans.settings.installations,
            CaptureControl(self.plans.settings.installations.source_timeout_seconds),
        )
        if observed != files:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Prepared installation bytes changed before activation.",
                409,
            )
        identifier = (
            plugin_identity(plan, payload.target_name)
            if plan.kind == "plugin"
            else skill_source(plan, target, payload.package.components[0], files).id
        )
        return InstallationJobResult(
            resource_kind=plan.kind,
            installed_resource_id=identifier,
            environment_id=payload.environment_id,
        )

    async def publish(self, transaction: Transaction, lease: JobLease, result: JobResult) -> None:
        if not isinstance(result, InstallationJobResult):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The installation has another result type.", 409
            )
        row = (
            (
                await transaction.connection.execute(
                    select(installation_plans).where(
                        installation_plans.c.id == lease.payload["plan_id"]
                    )
                )
            )
            .mappings()
            .one()
        )
        plan, payload = (
            InstallationPlan.model_validate(row["snapshot_json"]),
            InstallationPayload.model_validate(row["payload_json"]),
        )
        if plan.status == "completed":
            return
        if plan.job_id != lease.job.id or plan.digest != lease.payload.get("approved_digest"):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The installation approval no longer matches.", 403
            )
        files = await self.files(payload)
        await asyncio.to_thread(publish_content, payload.prepared)
        identifier = await publish_components(
            transaction,
            plan,
            payload.package,
            payload.target_name,
            Path(payload.target_root),
            files,
            payload.environment_id,
            Path(payload.prepared["environment"]) if "environment" in payload.prepared else None,
        )
        if identifier != result.installed_resource_id:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The published installation identity changed.", 409
            )
        updated = plan.model_copy(
            update={"version": plan.version + 1, "updated_at": utc_now(), "status": "completed"}
        )
        await transaction.update_versioned(
            installation_plans,
            plan.id,
            plan.version,
            {
                "status": "completed",
                "updated_at": updated.updated_at.isoformat(),
                "snapshot_json": updated.model_dump(mode="json"),
            },
        )
        await self.plans.event(transaction, updated)
