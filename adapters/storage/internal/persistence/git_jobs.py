"""Reserve repository mutation scope and managed-copy idleness with durable job transitions."""

from sqlalchemy import delete, insert, select

from zeekagent.adapters.storage.internal.persistence.change_tables import workspace_job_owners
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.git_operations import GitJobPayload
from zeekagent.domain.jobs import Job
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.working_copies import WorkingCopy


async def sync_git_job(transaction: Transaction, job: Job) -> str | None:
    if job.kind != "git":
        return None
    value = await transaction.connection.scalar(
        select(jobs.c.payload_json).where(jobs.c.id == job.id)
    )
    payload = GitJobPayload.model_validate(value)
    target = payload.target
    if job.status == "cancelling":
        return target.session_id
    held = job.status in {
        "queued",
        "running",
        "cancelling",
        "waiting_approval",
        "recovery_required",
    }
    owner = await transaction.connection.scalar(
        select(workspace_job_owners.c.job_id).where(
            workspace_job_owners.c.workspace_id == target.workspace_id
        )
    )
    if held:
        from zeekagent.adapters.storage.internal.persistence.workspace_access import workspace_busy

        if await workspace_busy(transaction.connection, target.workspace_id, job_id=job.id):
            raise ServiceError(
                ErrorCode.SESSION_BUSY, "The workspace must be idle for Git jobs.", 409
            )
        capture = await transaction.connection.scalar(
            select(working_copies.c.capture_job_id)
            .where(
                working_copies.c.workspace_id == target.workspace_id,
                working_copies.c.capture_job_id.is_not(None),
                working_copies.c.capture_job_id != job.id,
            )
            .limit(1)
        )
        if capture is not None:
            raise ServiceError(ErrorCode.SESSION_BUSY, "A snapshot job owns this repository.", 409)
        if owner not in {None, job.id}:
            raise ServiceError(
                ErrorCode.SESSION_BUSY, "Another mutation owns this repository.", 409
            )
        if owner is None:
            await transaction.connection.execute(
                insert(workspace_job_owners).values(workspace_id=target.workspace_id, job_id=job.id)
            )
    elif owner == job.id:
        await transaction.connection.execute(
            delete(workspace_job_owners).where(workspace_job_owners.c.job_id == job.id)
        )
        transaction.may_unblock_runs = True
    if target.working_copy_id:
        raw = await transaction.connection.scalar(
            select(working_copies.c.snapshot_json).where(
                working_copies.c.id == target.working_copy_id
            )
        )
        copy = WorkingCopy.model_validate(raw)
        if held:
            active = await transaction.connection.scalar(
                select(sessions.c.active_run_id).where(sessions.c.id == copy.session_id)
            )
            process = await transaction.connection.scalar(
                select(processes.c.id)
                .where(
                    processes.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                    == copy.id,
                    processes.c.status.in_(
                        ["starting", "running", "stopping", "recovery_required"]
                    ),
                )
                .limit(1)
            )
            if (
                copy.status != "ready"
                or active is not None
                or process is not None
                or copy.capture_job_id not in {None, job.id}
            ):
                raise ServiceError(
                    ErrorCode.SESSION_BUSY, "Git writes require an idle ready working copy.", 409
                )
        selected = job.id if held else None
        if held or copy.capture_job_id == job.id:
            if not held:
                transaction.may_unblock_runs = True
            updated = copy.model_copy(
                update={
                    "version": copy.version + 1,
                    "updated_at": utc_now(),
                    "capture_job_id": selected,
                }
            )
            await transaction.update_versioned(
                working_copies,
                copy.id,
                copy.version,
                {
                    "capture_job_id": selected,
                    "updated_at": updated.updated_at.isoformat(),
                    "snapshot_json": updated.model_dump(mode="json"),
                },
            )
    return target.session_id
