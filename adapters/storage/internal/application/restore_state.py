"""Fence restored queues and authorization without replaying external operations."""

import secrets
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.storage.internal.persistence import tables as tables
from zeekagent.adapters.storage.internal.persistence.approval_tables import approvals, grants
from zeekagent.adapters.storage.internal.persistence.configuration_tables import (
    configuration_mutations,
)
from zeekagent.adapters.storage.internal.persistence.continuation_tables import run_continuations
from zeekagent.adapters.storage.internal.persistence.hyperagent.recovery import fence_objectives
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_comparison import (
    RestoreComparison,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_reviews import (
    record_comparisons,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.restore_guard import (
    GUARD_KEY,
    PENDING_RUNS_KEY,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.approvals import Approval, Grant
from zeekagent.domain.database_restore import (
    ConfigurationWriteReview,
    RestoreEnvelope,
    RestoreReport,
)
from zeekagent.domain.jobs import Job
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.operations import Operation
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest, new_id, utc_now


async def fence_restored_state(
    database: Database,
    report_fields: dict[str, Any],
    comparisons: RestoreComparison,
) -> RestoreEnvelope:
    now = utc_now()
    stamp = int(now.timestamp() * 1_000_000)
    held_runs, held_jobs, unknown, reopened = [], [], [], []
    revoked = 0
    async with database.transaction() as transaction:
        connection = transaction.connection
        for value in await connection.scalars(
            select(runs.c.snapshot_json).where(
                runs.c.status.not_in(["succeeded", "failed", "cancelled"])
            )
        ):
            run = Run.model_validate(value)
            restored = run.model_copy(
                update={
                    "status": "recovery_required",
                    "version": max(run.version + 1, stamp),
                    "updated_at": now,
                }
            )
            await connection.execute(
                update(runs)
                .where(runs.c.id == run.id)
                .values(
                    status=restored.status,
                    version=restored.version,
                    updated_at=now.isoformat(),
                    worker_owner=None,
                    active_since=None,
                    clock_epoch=None,
                    clock_last_ns=None,
                    snapshot_json=restored.model_dump(mode="json"),
                )
            )
            held_runs.append(run.id)
        for value in await connection.scalars(
            select(jobs.c.snapshot_json).where(
                jobs.c.status.not_in(["succeeded", "failed", "cancelled"])
            )
        ):
            job = Job.model_validate(value)
            restored_job = job.model_copy(
                update={
                    "status": "recovery_required",
                    "version": max(job.version + 1, stamp),
                    "updated_at": now,
                    "diagnostics": [
                        *job.diagnostics,
                        Diagnostic(
                            code="database_restored",
                            severity="warning",
                            message="Review external effects before explicitly resuming "
                            "this restored job.",
                        ),
                    ],
                }
            )
            await connection.execute(
                update(jobs)
                .where(jobs.c.id == job.id)
                .values(
                    status=restored_job.status,
                    version=restored_job.version,
                    updated_at=now.isoformat(),
                    worker_token=None,
                    snapshot_json=restored_job.model_dump(mode="json"),
                )
            )
            held_jobs.append(job.id)
        for value in await connection.scalars(
            select(operations.c.snapshot_json).where(
                operations.c.status.in_(["running", "unknown", "not_started"])
            )
        ):
            operation = Operation.model_validate(value)
            status = "unknown" if operation.status in {"running", "unknown"} else "not_started"
            changed = operation.model_copy(
                update={
                    "status": status,
                    "version": max(operation.version + 1, stamp),
                    "updated_at": now,
                }
            )
            await connection.execute(
                update(operations)
                .where(operations.c.id == operation.id)
                .values(
                    status=status,
                    version=changed.version,
                    claim_token=None,
                    snapshot_json=changed.model_dump(mode="json"),
                )
            )
            if status == "unknown":
                unknown.append(operation.id)
        pending_operation_ids = select(operations.c.id).where(
            operations.c.status == "not_started",
            operations.c.run_id.in_(held_runs) | operations.c.job_id.in_(held_jobs),
        )
        for value in await connection.scalars(
            select(approvals.c.snapshot_json).where(
                approvals.c.operation_id.in_(pending_operation_ids),
                approvals.c.status.in_(["pending", "approved"]),
            )
        ):
            approval = Approval.model_validate(value)
            renewed = approval.model_copy(
                update={
                    "status": "pending",
                    "continuation_job_id": None,
                    "version": max(approval.version + 1, stamp),
                    "updated_at": now,
                }
            )
            await connection.execute(
                update(approvals)
                .where(approvals.c.id == approval.id)
                .values(
                    status="pending",
                    version=renewed.version,
                    decision_json=None,
                    snapshot_json=renewed.model_dump(mode="json"),
                )
            )
            reopened.append(approval.id)
            if approval.run_id is not None:
                raw = await connection.scalar(
                    select(runs.c.snapshot_json).where(runs.c.id == approval.run_id)
                )
                owner = Run.model_validate(raw)
                owner.pending_approval_ids = sorted(set(owner.pending_approval_ids) | {approval.id})
                await connection.execute(
                    update(runs)
                    .where(runs.c.id == owner.id)
                    .values(snapshot_json=owner.model_dump(mode="json"))
                )
        for value in await connection.scalars(select(grants.c.snapshot_json)):
            grant = Grant.model_validate(value)
            if grant.revoked_at is None:
                changed_grant = grant.model_copy(
                    update={
                        "revoked_at": now,
                        "updated_at": now,
                        "version": max(grant.version + 1, stamp),
                    }
                )
                await connection.execute(
                    update(grants)
                    .where(grants.c.id == grant.id)
                    .values(
                        version=changed_grant.version,
                        snapshot_json=changed_grant.model_dump(mode="json"),
                    )
                )
                revoked += 1
        await connection.execute(
            update(run_continuations)
            .where(run_continuations.c.status != "consumed")
            .values(status="blocked")
        )
        blocked_writes = []
        for row in (
            await connection.execute(
                select(configuration_mutations).where(configuration_mutations.c.state == "prepared")
            )
        ).mappings():
            blocked_writes.append(
                ConfigurationWriteReview(
                    id=row["id"],
                    path=row["pending_path"],
                    base_digest=row["base_digest"],
                    target_digest=row["target_digest"],
                )
            )
        await connection.execute(
            update(configuration_mutations)
            .where(configuration_mutations.c.state == "prepared")
            .values(state="conflict", pending_path=None, updated_at=now.isoformat())
        )
        for table in (
            tables.page_cursors,
            tables.list_snapshot_items,
            tables.list_snapshots,
            tables.idempotency,
            tables.events,
        ):
            await connection.execute(delete(table))
        epoch = new_id("epoch")
        held_goals = await fence_objectives(connection, now.isoformat())
        comparison_digest = await record_comparisons(
            connection, comparisons, epoch, now.isoformat()
        )
        report = RestoreReport(
            **report_fields,
            event_epoch=epoch,
            held_run_ids=held_runs,
            held_job_ids=held_jobs,
            held_objective_ids=held_goals,
            coordination_review_digest=comparison_digest,
            unknown_operation_ids=unknown,
            reopened_approval_ids=reopened,
            revoked_grants=revoked,
            blocked_configuration_writes=blocked_writes,
        )
        envelope = RestoreEnvelope(
            report=report, review_digest=content_digest(report.model_dump(mode="json"))
        )
        for key, value in {
            "event_epoch": epoch,
            "event_signing_key": secrets.token_urlsafe(32),
            "event_retention_floor": 0,
            PENDING_RUNS_KEY: held_runs,
            GUARD_KEY: envelope.model_dump(mode="json"),
        }.items():
            await connection.execute(
                insert(tables.service_meta)
                .values(key=key, value_json=value)
                .on_conflict_do_update(
                    index_elements=[tables.service_meta.c.key], set_={"value_json": value}
                )
            )
    return envelope
