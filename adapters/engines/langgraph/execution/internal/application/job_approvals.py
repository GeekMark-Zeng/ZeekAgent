"""Suspend background jobs at durable review boundaries and atomically queue decisions."""

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.internal.application.approvals import (
    ApprovalService,
    get_approval,
)
from zeekagent.adapters.storage.api.approval_tables import approvals
from zeekagent.adapters.storage.api.job_tables import jobs
from zeekagent.adapters.storage.api.jobs import JobLease, JobService, job_event, job_row
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.domain.approvals import Approval
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import Job
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import utc_now


class JobSuspended(Exception):
    """The handler released its lease to wait for a durable approval decision."""


class JobApprovalService:
    def __init__(self, service: JobService, reviews: ApprovalService):
        self.jobs, self.reviews = service, reviews

    async def review(self, lease: JobLease, operation_id: str, *, high_risk: bool) -> None:
        approval = await self.reviews.request(operation_id, high_risk=high_risk)
        await self.wait(lease, approval.id)

    async def wait(self, lease: JobLease, approval_id: str) -> None:
        async with self.jobs.database.transaction() as transaction:
            row = await job_row(transaction, lease.job.id)
            current = Job.model_validate(row["snapshot_json"])
            if current.status != "running" or row["worker_token"] != lease.token:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The worker no longer owns this review boundary.",
                    409,
                )
            approval = await get_approval(transaction, approval_id)
            if approval.job_id != current.id:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The approval belongs to another job.", 403
                )
            if approval.status == "approved":
                return
            if approval.status != "pending":
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "The background operation was not approved.", 403
                )
            waiting = current.model_copy(
                update={
                    "status": "waiting_approval",
                    "version": current.version + 1,
                    "updated_at": utc_now(),
                    "diagnostics": [
                        Diagnostic(
                            code="approval_required",
                            severity="info",
                            message="The background job is waiting for a decision.",
                            details={"approval_id": approval.id},
                        )
                    ],
                }
            )
            await transaction.update_versioned(
                jobs,
                current.id,
                current.version,
                {
                    "status": waiting.status,
                    "updated_at": waiting.updated_at.isoformat(),
                    "worker_token": None,
                    "snapshot_json": waiting.model_dump(mode="json"),
                },
            )
            await job_event(transaction, waiting)
        raise JobSuspended()

    async def queue_decision(self, transaction: Transaction, approval: Approval) -> bool:
        if approval.job_id is None:
            return False
        row = await job_row(transaction, approval.job_id)
        current = Job.model_validate(row["snapshot_json"])
        if current.status != "waiting_approval":
            return False
        if (
            approval.status == "approved"
            and await transaction.connection.scalar(
                select(approvals.c.id)
                .where(
                    approvals.c.job_id == current.id,
                    approvals.c.status == "pending",
                )
                .limit(1)
            )
            is not None
        ):
            return False
        queued = current.model_copy(
            update={
                "status": "queued",
                "version": current.version + 1,
                "updated_at": utc_now(),
                "diagnostics": [],
            }
        )
        await transaction.update_versioned(
            jobs,
            current.id,
            current.version,
            {
                "status": "queued",
                "updated_at": queued.updated_at.isoformat(),
                "worker_token": None,
                "snapshot_json": queued.model_dump(mode="json"),
            },
        )
        await job_event(transaction, queued)
        return True
