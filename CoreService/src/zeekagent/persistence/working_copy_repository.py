"""Keep copy status consistent with its job transaction."""

from sqlalchemy import select

from zeekagent.domain.jobs import Job, WorkingCopyJobResult
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.persistence.transactions import Transaction
from zeekagent.persistence.working_copy_tables import working_copies


async def sync_copy_job(transaction: Transaction, job: Job) -> str | None:
    if job.kind != "working_copy":
        return None
    value = await transaction.connection.scalar(
        select(working_copies.c.snapshot_json).where(working_copies.c.job_id == job.id)
    )
    if value is None:
        return None
    copy = WorkingCopy.model_validate(value)
    copy.version += 1
    copy.updated_at = utc_now()
    copy.diagnostics = [
        item for item in copy.diagnostics if item.severity == "info"
    ] + job.diagnostics
    if isinstance(job.result, WorkingCopyJobResult) and job.status == "succeeded":
        copy.status = "ready"
        copy.root_path = job.result.root_path
    else:
        copy.status = "preparing" if job.status in {"queued", "running"} else "failed"
    await transaction.update_versioned(
        working_copies,
        copy.id,
        copy.version - 1,
        {
            "status": copy.status,
            "updated_at": copy.updated_at.isoformat(),
            "snapshot_json": copy.model_dump(mode="json"),
        },
    )

    return copy.session_id
