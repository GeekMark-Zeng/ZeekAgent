"""Read the retained review checkpoint outside the business write transaction."""

from typing import TYPE_CHECKING

from zeekagent.adapters.storage.api.approval_continuations import (
    ReviewBoundary,
    record_admission,
    validate_review,
)
from zeekagent.adapters.storage.api.jobs import JobLease
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import ApprovalContinuationJobResult
from zeekagent.domain.run_resume import RunResume

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
        RunContinuationService,
    )


async def prepare_review(
    service: "RunContinuationService", lease: JobLease
) -> ApprovalContinuationJobResult:
    from zeekagent.adapters.engines.langgraph.agent.internal.application.checkpoints import (
        checkpoint_config,
    )

    boundary = ReviewBoundary.model_validate(
        {key: lease.payload.get(key) for key in ReviewBoundary.model_fields}
    )
    if lease.job.run_id != boundary.run_id:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The review job has a different Run owner.", 409
        )
    receipt = ApprovalContinuationJobResult(
        run_id=boundary.run_id,
        generation=boundary.generation,
        checkpoint_id=boundary.checkpoint.checkpoint_id,
        approval_id=boundary.approval_id,
        approval_version=boundary.approval_version,
    )
    completed = lease.payload.get("admission_receipt")
    if completed is not None:
        if ApprovalContinuationJobResult.model_validate(completed) != receipt:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The saved admission receipt has a different owner.",
                409,
            )
        return receipt
    saved = await service.saver.aget_tuple(checkpoint_config(boundary.checkpoint))
    async with service.database.transaction() as tx:
        await validate_review(tx, lease, boundary)
        await service.admit(
            tx,
            boundary.run_id,
            RunResume(
                expected_version=boundary.run_version,
                expected_generation=boundary.generation,
                action="continue",
                checkpoint_ref=boundary.checkpoint,
            ),
            boundary.run_version,
            saved,
            False,
            approval_job_id=lease.job.id,
        )
        await record_admission(tx, lease, receipt)
    return receipt
