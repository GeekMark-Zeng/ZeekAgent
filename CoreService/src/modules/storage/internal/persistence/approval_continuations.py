"""Persist the exact review boundary and prepare its continuation without holding a writer."""

from collections.abc import Callable

from sqlalchemy import func, select, update
from sqlalchemy.dialects.sqlite import insert

from zeekagent.domain.approvals import Approval
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import ApprovalContinuationJobResult
from zeekagent.domain.models import StrictModel
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import CheckpointRef
from zeekagent.domain.tool_permissions import require_permission_epoch
from zeekagent.modules.contracts.api.run_model_routes import require_routes
from zeekagent.modules.storage.internal.application.jobs import JobLease, JobService, job_row
from zeekagent.modules.storage.internal.persistence.approval_tables import approvals
from zeekagent.modules.storage.internal.persistence.checkpoint_retention import require_checkpoint
from zeekagent.modules.storage.internal.persistence.continuation_tables import run_continuations
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.operation_tables import (
    operations,
    retention_pins,
)
from zeekagent.modules.storage.internal.persistence.run_access import (
    read_run_access,
    read_run_model_routes,
)
from zeekagent.modules.storage.internal.persistence.run_repository import run_record, run_row
from zeekagent.modules.storage.internal.persistence.run_tables import (
    config_snapshots,
    run_questions,
    runs,
)
from zeekagent.modules.storage.internal.persistence.transactions import Transaction, database_epoch


class ReviewBoundary(StrictModel):
    approval_id: str
    approval_version: int
    action_digest: str
    session_id: str
    run_id: str
    run_version: int
    generation: int
    checkpoint: CheckpointRef
    epoch: str


async def register_review(
    tx: Transaction,
    service: JobService,
    approval: Approval,
    checkpoint_key: Callable[[CheckpointRef], str],
) -> str | bool:
    if not approval.run_id:
        return False
    run = (
        await tx.connection.execute(
            select(
                runs.c.id,
                runs.c.session_id,
                runs.c.generation,
                runs.c.version,
                runs.c.snapshot_json["checkpoint_ref"].label("checkpoint"),
            ).where(
                runs.c.id == approval.run_id,
                runs.c.status == "waiting_approval",
                runs.c.generation == approval.generation,
                runs.c.snapshot_json["checkpoint_sync"].as_string() == "confirmed",
                func.json_array_length(runs.c.snapshot_json, "$.pending_approval_ids") == 0,
            )
        )
    ).one_or_none()
    if run is None or run.checkpoint is None:
        return False
    reference = CheckpointRef.model_validate(run.checkpoint)
    if await tx.connection.scalar(
        select(run_questions.c.id)
        .where(
            run_questions.c.run_id == run.id,
            run_questions.c.generation == run.generation,
            run_questions.c.status == "pending",
        )
        .limit(1)
    ):
        return False
    current = (
        await tx.connection.execute(
            select(
                run_continuations.c.status,
                run_continuations.c.payload["generation"].as_integer().label("generation"),
                run_continuations.c.payload["checkpoint_ref"].label("checkpoint"),
            ).where(run_continuations.c.run_id == run.id)
        )
    ).one_or_none()
    if current and current.status in {"queued", "claimed", "approval_pending"}:
        return bool(
            current.status == "queued"
            and current.generation == run.generation
            and current.checkpoint == run.checkpoint
        )
    boundary = ReviewBoundary(
        approval_id=approval.id,
        approval_version=approval.version,
        action_digest=approval.action_digest,
        session_id=run.session_id,
        run_id=run.id,
        run_version=run.version,
        generation=run.generation,
        checkpoint=reference,
        epoch=await database_epoch(tx.connection),
    )
    result = await service.enqueue_in_transaction(
        tx,
        "approval_continuation",
        boundary.model_dump(mode="json"),
        recovery_policy="restart",
        run_id=run.id,
    )
    identifier = str(result.body["job_id"])
    await tx.connection.execute(
        insert(retention_pins).values(
            target_kind="checkpoint",
            target_id=checkpoint_key(reference),
            owner_kind="job",
            owner_id=identifier,
            reason="Verify the recorded approval continuation",
        )
    )
    marker = {
        "approval_job_id": identifier,
        "generation": run.generation,
        "checkpoint_ref": reference.model_dump(mode="json"),
    }
    await tx.connection.execute(
        insert(run_continuations)
        .values(
            run_id=run.id,
            status="approval_pending",
            payload=marker,
        )
        .on_conflict_do_update(
            index_elements=[run_continuations.c.run_id],
            set_={"status": "approval_pending", "payload": marker},
        )
    )
    return identifier


async def validate_review(tx: Transaction, lease: JobLease, boundary: ReviewBoundary) -> None:
    job = await job_row(tx, lease.job.id)
    if job["worker_token"] != lease.token or job["status"] != "running":
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The continuation job no longer owns this attempt.",
            409,
        )
    if boundary.epoch != await database_epoch(tx.connection):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The decision belongs to an earlier database epoch.",
            409,
        )
    owner = await run_row(tx.connection, boundary.run_id)
    run = run_record(owner)
    review = await tx.connection.scalar(
        select(approvals.c.snapshot_json).where(approvals.c.id == boundary.approval_id)
    )
    approval = Approval.model_validate(review)
    if (
        approval.continuation_job_id != lease.job.id
        or approval.version != boundary.approval_version
        or approval.status not in {"approved", "rejected", "superseded"}
        or approval.action_digest != boundary.action_digest
        or approval.run_id != run.id
        or approval.generation != boundary.generation
        or run.session_id != boundary.session_id
        or run.status != "waiting_approval"
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The reviewed execution is no longer waiting at this decision.",
            409,
        )
    _, authority = await read_run_access(tx.connection, run.session_id, run.id)
    if authority is not None and authority.allowed_model_routes is not None:
        prepared = (
            await tx.connection.execute(
                select(operations.c.snapshot_json["permission_epoch"].as_integer())
                .join(approvals, approvals.c.operation_id == operations.c.id)
                .where(approvals.c.id == boundary.approval_id, operations.c.run_id == run.id)
            )
        ).one()
        require_permission_epoch(prepared[0] or 0, authority.permission_epoch)
        raw_binding = await tx.connection.scalar(
            select(config_snapshots.c.snapshot_json["model_binding"]).where(
                config_snapshots.c.id == owner["config_snapshot_id"],
                config_snapshots.c.digest == run.config_digest,
            )
        )
        require_routes(
            ModelBinding.model_validate(raw_binding),
            await read_run_model_routes(tx.connection, run.session_id, run.id),
        )
    await require_checkpoint(tx.connection, boundary.checkpoint)


async def record_admission(
    tx: Transaction, lease: JobLease, receipt: ApprovalContinuationJobResult
) -> None:
    await tx.connection.execute(
        update(jobs)
        .where(jobs.c.id == lease.job.id)
        .values(
            payload_json={**lease.payload, "admission_receipt": receipt.model_dump(mode="json")}
        )
    )


async def require_review_owner(
    tx: Transaction,
    status: str | None,
    owner: str | None,
    approval_job_id: str | None,
    explicit: bool,
) -> None:
    if status != "approval_pending" and approval_job_id is None:
        return
    if status == "approval_pending" and owner == approval_job_id and owner is not None:
        return
    if explicit and owner and approval_job_id is None:
        state = await tx.connection.scalar(select(jobs.c.status).where(jobs.c.id == owner))
        if state in {"failed", "cancelled", "recovery_required"}:
            return
    raise ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT, "A different continuation owns this review.", 409
    )
