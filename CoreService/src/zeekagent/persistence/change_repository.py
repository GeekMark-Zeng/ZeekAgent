"""Transactional review records and reservations coordinated with the Job lifecycle."""

from sqlalchemy import delete, insert, select, update

from zeekagent.domain.changes import ChangeFile, ChangeSet, FileSelection, SelectedFiles
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.jobs import ApplyJobResult, Job
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.persistence.change_tables import apply_owners, change_files, changesets
from zeekagent.persistence.conversation_tables import sessions
from zeekagent.persistence.job_tables import jobs
from zeekagent.persistence.transactions import Transaction
from zeekagent.persistence.working_copy_tables import working_copies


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


def select_files(files: list[ChangeFile], selection: FileSelection) -> list[ChangeFile]:
    if isinstance(selection, SelectedFiles):
        selected = set(selection.file_ids)
        if selected - {item.id for item in files}:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The selection contains unknown file IDs.", 422
            )
        return [item for item in files if item.id in selected]
    return files


async def save_changeset(transaction: Transaction, value: ChangeSet) -> None:
    previous = value.version
    value.version += 1
    value.updated_at = utc_now()
    await transaction.update_versioned(
        changesets,
        value.id,
        previous,
        {
            "updated_at": value.updated_at.isoformat(),
            "snapshot_json": value.model_dump(mode="json"),
        },
    )
    session_id = await transaction.connection.scalar(
        select(changesets.c.session_id).where(changesets.c.id == value.id)
    )
    await transaction.append_event(
        EventDraft(
            type="changeset.changed",
            session_id=session_id,
            payload={
                "changeset_id": value.id,
                "working_copy_id": value.working_copy_id,
                "version": value.version,
                "digest": value.digest,
                "status": value.status,
                "file_count": value.file_count,
            },
        )
    )


async def sync_change_job(transaction: Transaction, job: Job) -> str | None:
    if job.kind not in {"changeset", "apply"}:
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
    if job.status in {"queued", "running"}:
        from zeekagent.persistence.workspace_access import workspace_busy

        if (copy.storage_mode == "workspace" or job.kind == "apply") and await workspace_busy(
            transaction.connection, copy.workspace_id, job_id=job.id
        ):
            raise ServiceError(
                ErrorCode.SESSION_BUSY, "The workspace must be idle for file jobs.", 409
            )
    if job.kind == "changeset":
        if job.status in {"queued", "running"}:
            active = await transaction.connection.scalar(
                select(sessions.c.active_run_id).where(sessions.c.id == copy.session_id)
            )
            if (
                copy.status != "ready"
                or active is not None
                or copy.capture_job_id not in {None, job.id}
            ):
                raise ServiceError(
                    ErrorCode.SESSION_BUSY, "The working copy must be idle for capture.", 409
                )
            owner = await transaction.connection.scalar(
                select(apply_owners.c.job_id).where(
                    apply_owners.c.workspace_id == copy.workspace_id
                )
            )
            if owner is not None:
                raise ServiceError(
                    ErrorCode.SESSION_BUSY, "The workspace is being applied or reconciled.", 409
                )
            copy.capture_job_id = job.id
        elif copy.capture_job_id == job.id:
            copy.capture_job_id = None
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
    else:
        value = await read_changeset(transaction, str(payload["changeset_id"]))
        if job.status in {"queued", "running"}:
            owner = await transaction.connection.scalar(
                select(apply_owners.c.job_id).where(
                    apply_owners.c.workspace_id == copy.workspace_id
                )
            )
            if owner not in {None, job.id} or copy.capture_job_id is not None:
                raise ServiceError(
                    ErrorCode.SESSION_BUSY, "An apply or capture already owns this workspace.", 409
                )
            if owner is None:
                await transaction.connection.execute(
                    insert(apply_owners).values(workspace_id=copy.workspace_id, job_id=job.id)
                )
            value.status = "applying"
            value.active_job_id = job.id
        elif job.status == "succeeded" and isinstance(job.result, ApplyJobResult):
            all_files = await read_files(transaction, value.id)
            value.status = (
                "partially_applied"
                if job.result.status == "applied" and any(not item.applied for item in all_files)
                else job.result.status
            )
            value.active_job_id = None
            await transaction.connection.execute(
                delete(apply_owners).where(apply_owners.c.job_id == job.id)
            )
        elif job.status == "cancelled":
            value.status = "conflict"
            value.active_job_id = None
            await transaction.connection.execute(
                delete(apply_owners).where(apply_owners.c.job_id == job.id)
            )
        else:
            value.status = "recovery_required"
            value.active_job_id = job.id
        await save_changeset(transaction, value)
    return copy.session_id


async def store_files(transaction: Transaction, identifier: str, files: list[ChangeFile]) -> None:
    for item in files:
        await transaction.connection.execute(
            update(change_files)
            .where(change_files.c.changeset_id == identifier, change_files.c.file_id == item.id)
            .values(snapshot_json=item.model_dump(mode="json"))
        )
