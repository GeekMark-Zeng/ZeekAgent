"""Reflect durable job outcomes in their frozen installation plans."""

from sqlalchemy import select

from zeekagent.adapters.storage.internal.persistence.installation_tables import (
    installation_plans,
    plugin_installations,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.installations import InstallationPlan
from zeekagent.domain.jobs import Job
from zeekagent.domain.serialization import utc_now


async def require_installation_claim(transaction: Transaction, identifier: str) -> None:
    row = (
        (
            await transaction.connection.execute(
                select(installation_plans).where(installation_plans.c.id == identifier)
            )
        )
        .mappings()
        .one()
    )
    competing = await transaction.connection.scalar(
        select(installation_plans.c.id)
        .where(
            installation_plans.c.kind == row["kind"],
            installation_plans.c.scope_key == row["scope_key"],
            installation_plans.c.target_name == row["target_name"],
            installation_plans.c.status == "executing",
            installation_plans.c.job_id.is_not(None),
            installation_plans.c.id != identifier,
        )
        .limit(1)
    )
    installed = None
    if row["kind"] == "plugin":
        installed = await transaction.connection.scalar(
            select(plugin_installations.c.id)
            .where(
                plugin_installations.c.scope_key == row["scope_key"],
                plugin_installations.c.name == row["target_name"],
                plugin_installations.c.deleted.is_(False),
                plugin_installations.c.plan_id != identifier,
            )
            .limit(1)
        )
    if competing is not None or installed is not None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "Another installation owns this namespace.", 409
        )


async def sync_installation_job(transaction: Transaction, job: Job) -> None:
    if job.kind != "installation":
        return
    value = await transaction.connection.scalar(
        select(installation_plans.c.snapshot_json).where(installation_plans.c.job_id == job.id)
    )
    if value is None:
        return
    plan = InstallationPlan.model_validate(value)
    status = (
        "completed"
        if job.status == "succeeded"
        else "failed"
        if job.status in {"failed", "cancelled", "recovery_required"}
        else "executing"
    )
    if plan.status == status:
        return
    updated = plan.model_copy(
        update={
            "status": status,
            "version": plan.version + 1,
            "updated_at": utc_now(),
            "diagnostics": [*plan.diagnostics, *job.diagnostics],
        }
    )
    await transaction.update_versioned(
        installation_plans,
        plan.id,
        plan.version,
        {
            "status": status,
            "updated_at": updated.updated_at.isoformat(),
            "snapshot_json": updated.model_dump(mode="json"),
        },
    )
    await transaction.append_event(
        EventDraft(
            type="configuration.changed",
            job_id=job.id,
            payload={
                "resource_id": plan.id,
                "resource_kind": "installation_plan",
                "version": updated.version,
                "config_digest": plan.digest,
            },
        )
    )
