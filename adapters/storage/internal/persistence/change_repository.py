"""Transactional review records and reservations coordinated with the Job lifecycle."""

from sqlalchemy import select

from zeekagent.adapters.storage.internal.persistence.change_tables import change_files, changesets
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.changes import ChangeFile, ChangeSet
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import Job
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.working_copies import WorkingCopy


async def read_changeset(transaction: Transaction, identifier: str) -> ChangeSet:
    value = await transaction.connection.scalar(
        select(changesets.c.snapshot_json).where(changesets.c.id == identifier)
    )
    if value is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "ChangeSet not found.", 404)
    return ChangeSet.model_validate(value)


async def read_files(transaction: Transaction, identifier: str) -> list[ChangeFile]:
    values = (
        (
            await transaction.connection.execute(
                select(change_files.c.snapshot_json)
                .where(change_files.c.changeset_id == identifier)
                .order_by(change_files.c.ordinal)
            )
        )
        .scalars()
        .all()
    )
    return [ChangeFile.model_validate(value) for value in values]


async def sync_change_job(transaction: Transaction, job: Job) -> str | None:
    if job.kind != "changeset":
        return None
    payload = await transaction.connection.scalar(
        select(jobs.c.payload_json).where(jobs.c.id == job.id)
    )
    assert isinstance(payload, dict)
    copy = WorkingCopy.model_validate(
        await transaction.connection.scalar(
            select(working_copies.c.snapshot_json).where(
                working_copies.c.id == payload["working_copy_id"]
            )
        )
    )
    if job.status == "cancelling":
        return copy.session_id
    if job.status in {"queued", "running"}:
        from zeekagent.adapters.storage.internal.persistence.workspace_access import workspace_busy

        if await workspace_busy(transaction.connection, copy.workspace_id, job_id=job.id):
            raise ServiceError(
                ErrorCode.SESSION_BUSY, "The workspace must be idle for file jobs.", 409
            )
        active = await transaction.connection.scalar(
            select(sessions.c.active_run_id).where(sessions.c.id == copy.session_id)
        )
        if (
            copy.status != "ready"
            or active is not None
            or copy.capture_job_id not in {None, job.id}
        ):
            raise ServiceError(
                ErrorCode.SESSION_BUSY, "The workspace must be idle for capture.", 409
            )
        copy.capture_job_id = job.id
    elif copy.capture_job_id == job.id:
        copy.capture_job_id = None
        transaction.may_unblock_runs = True
    copy.version += 1
    copy.updated_at = utc_now()
    await transaction.update_versioned(
        working_copies,
        copy.id,
        copy.version - 1,
        {
            "capture_job_id": copy.capture_job_id,
            "updated_at": copy.updated_at.isoformat(),
            "snapshot_json": copy.model_dump(mode="json"),
        },
    )
    return copy.session_id
