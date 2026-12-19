"""Keep copy status consistent with its job transaction."""

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.storage.internal.persistence.fork_anchors import confirm_snapshot
from zeekagent.adapters.storage.internal.persistence.hyperagent.copy_blockers import (
    FAILED_COPY,
    sync_copy_blocker,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.jobs import ForkJobResult, Job, WorkingCopyJobResult
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.working_copies import WorkingCopy


async def sync_copy_job(
    transaction: Transaction, job: Job, admission: dict[str, JsonValue] | None
) -> tuple[str | None, str | None]:
    if job.kind not in {"working_copy", "fork"}:
        return None, None
    if admission is not None:
        # The copy binding is inserted later in this same admission transaction.
        # Subsequent status events must use the persisted binding instead.
        session_id = admission.get("session_id")
        copy_id = admission.get("working_copy_id")
        return (
            session_id if isinstance(session_id, str) else None,
            copy_id if isinstance(copy_id, str) else None,
        )
    value = await transaction.connection.scalar(
        select(working_copies.c.snapshot_json).where(working_copies.c.job_id == job.id)
    )
    if value is None:
        return None, None
    copy = WorkingCopy.model_validate(value)
    previous_status = copy.status
    copy.version += 1
    copy.updated_at = utc_now()
    copy.diagnostics = [
        item for item in copy.diagnostics if item.severity == "info"
    ] + job.diagnostics
    if isinstance(job.result, (WorkingCopyJobResult, ForkJobResult)) and job.status == "succeeded":
        assert job.result.root_path is not None
        copy.status = "ready"
        copy.root_path = job.result.root_path
    else:
        copy.status = "preparing" if job.status in {"queued", "running", "cancelling"} else "failed"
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

    if copy.status == "ready":
        await confirm_snapshot(transaction, copy.session_id, copy.id, copy.base_snapshot_id, 0)
        transaction.may_unblock_runs = True
    if copy.status != previous_status and (
        copy.status in FAILED_COPY or previous_status in FAILED_COPY
    ):
        await sync_copy_blocker(transaction, copy.session_id)

    return copy.session_id, copy.id
