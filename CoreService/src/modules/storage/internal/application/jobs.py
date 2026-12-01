"""Idempotent job acceptance, exclusive dispatch, and result publication."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import func, insert, select, update
from sqlalchemy.engine import RowMapping

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.jobs import (
    ExportJobResult,
    Job,
    JobAccepted,
    JobKind,
    JobResult,
    JobResume,
    JobStatus,
    WorkspaceExportJobResult,
)
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.modules.storage.internal.persistence.approval_repository import supersede_approvals
from zeekagent.modules.storage.internal.persistence.change_repository import sync_change_job
from zeekagent.modules.storage.internal.persistence.execution_tables import (
    attempts,
    invocations,
    message_streams,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.job_events import (
    planning_progress,
    review_progress,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import (
    MODEL_JOBS,
    coordination_enabled,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.operation_tables import operations
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import (
    Database,
    MutationResult,
    Transaction,
)
from zeekagent.modules.storage.internal.persistence.working_copy_repository import sync_copy_job


@dataclass(frozen=True)
class JobLease:
    job: Job
    payload: dict[str, JsonValue]
    token: str
    recovery_policy: Literal["restart", "reconcile"]


class JobLeaseLost(ServiceError):
    def __init__(self) -> None:
        super().__init__(
            ErrorCode.DEPENDENCY_CONFLICT, "This worker no longer owns the job attempt.", 409
        )


JobPublisher = Callable[[Transaction, JobLease, JobResult], Awaitable[None]]


async def job_row(transaction: Transaction, job_id: str) -> RowMapping:
    row = (
        (await transaction.connection.execute(select(jobs).where(jobs.c.id == job_id)))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Job not found.", 404)
    return row


async def job_event(transaction: Transaction, job: Job) -> None:
    from zeekagent.modules.storage.internal.persistence.installation_jobs import (
        sync_installation_job,
    )

    if job.kind == "hyper_coordination" and job.status in {
        "queued",
        "running",
        "failed",
        "recovery_required",
    }:
        await planning_progress(transaction, job)
    if job.kind == "hyper_review" and job.status != "queued":
        await review_progress(transaction, job)
    if job.kind == "hyper_conversation" and job.version > 1 and job.status != "succeeded":
        from zeekagent.modules.storage.internal.persistence.hyperagent.chat_turns import changed
        from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
            conversation_turns,
        )

        turn = conversation_turns.c
        pending = (turn.job_id == job.id) & (turn.status == "pending")
        if job.status in {"failed", "cancelled", "recovery_required"}:
            chat = await transaction.connection.scalar(
                update(conversation_turns)
                .where(pending)
                .values(
                    status="failed",
                    reason=job.diagnostics[0].code if job.diagnostics else job.status,
                    responded_at=utc_now().isoformat(),
                )
                .returning(turn.conversation_id)
            )
        else:
            chat = await transaction.connection.scalar(select(turn.conversation_id).where(pending))
        if chat:
            await changed(transaction, chat)
    if job.kind == "workspace_registration" and job.version > 1:
        from zeekagent.modules.storage.internal.persistence.hyperagent.registration_history import (
            registration_progress,
        )

        await registration_progress(transaction, job.id)
    if job.kind == "hyper_experience" and job.status in {"succeeded", "failed", "cancelled"}:
        from zeekagent.modules.storage.internal.persistence.hyperagent.experience_sources import (
            finish_experience,
        )

        await finish_experience(transaction, job)
    await sync_installation_job(transaction, job)
    from zeekagent.modules.storage.internal.persistence.git_jobs import sync_git_job

    git_session_id = await sync_git_job(transaction, job)
    session_id = await sync_copy_job(transaction, job)
    session_id = await sync_change_job(transaction, job) or session_id or git_session_id
    if session_id is None and job.run_id is not None:
        session_id = await transaction.connection.scalar(
            select(runs.c.session_id).where(runs.c.id == job.run_id)
        )
    if session_id is None and job.kind in {
        "workflow_conversion",
        "session_title",
        "session_delete",
    }:
        session_id = await transaction.connection.scalar(
            select(jobs.c.payload_json["session_id"].as_string()).where(jobs.c.id == job.id)
        )
    boundary = None
    if job.kind == "approval_continuation" and job.status in {
        "failed",
        "recovery_required",
        "cancelled",
    }:
        limit = runs.c.snapshot_json["execution_limit"]
        boundary = (
            await transaction.connection.execute(
                select(
                    runs.c.generation,
                    runs.c.status,
                    limit["work_item_id"].as_string().label("item"),
                    limit["id"].as_string().label("grant"),
                )
                .select_from(jobs.join(runs, runs.c.id == jobs.c.run_id))
                .where(
                    jobs.c.id == job.id,
                    jobs.c.payload_json["generation"].as_integer() == runs.c.generation,
                )
            )
        ).one_or_none()
    event = await transaction.append_event(
        EventDraft(
            type="job.status",
            session_id=session_id,
            job_id=job.id,
            run_id=job.run_id,
            generation=boundary.generation if boundary else None,
            payload={
                "job_id": job.id,
                "version": job.version,
                "status": job.status,
                "result_url": f"/api/v1/jobs/{job.id}" if job.result is not None else None,
            },
        )
    )
    if boundary and boundary.item and boundary.grant:
        from zeekagent.modules.storage.internal.persistence.hyperagent.execution_events import (
            report_event,
        )

        await report_event(
            transaction,
            event,
            work_item_id=boundary.item,
            limit_id=boundary.grant,
            status=boundary.status,
            version=job.version,
            subject="approval_continuation",
            source_id=job.id,
        )
    if (
        job.status in {"queued", "cancelling"}
        or job.kind in {"hyper_coordination", "hyper_review", "hyper_conversation"}
        and job.status in {"succeeded", "failed", "cancelled", "recovery_required"}
    ):
        transaction.may_unblock_jobs = True
    if job.kind == "approval_continuation" and job.status in {"succeeded", "cancelled"}:
        from sqlalchemy import delete

        from zeekagent.modules.storage.internal.persistence.operation_tables import retention_pins

        await transaction.connection.execute(
            delete(retention_pins).where(
                retention_pins.c.target_kind == "checkpoint",
                retention_pins.c.owner_kind == "job",
                retention_pins.c.owner_id == job.id,
            )
        )


class JobService:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def get(self, job_id: str) -> Job:
        async with self.database.engine.connect() as connection:
            value = await connection.scalar(select(jobs.c.snapshot_json).where(jobs.c.id == job_id))
        if value is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Job not found.", 404)
        return Job.model_validate(value)

    async def cancelling_ids(self, active: set[str]) -> set[str]:
        if not active:
            return set()
        async with self.database.engine.connect() as connection:
            return set(
                await connection.scalars(
                    select(jobs.c.id).where(
                        jobs.c.id.in_(active),
                        (jobs.c.status == "cancelling")
                        | (jobs.c.kind.in_(MODEL_JOBS) & jobs.c.worker_token.is_(None)),
                    )
                )
            )

    async def suspend_coordination(self, tx: Transaction) -> None:
        rows = await tx.connection.scalars(
            select(jobs.c.snapshot_json).where(
                jobs.c.kind.in_(MODEL_JOBS), jobs.c.status == "running"
            )
        )
        for value in rows:
            job = Job.model_validate(value)
            version = job.version
            job.status, job.version, job.updated_at = "queued", version + 1, utc_now()
            await tx.update_versioned(
                jobs,
                job.id,
                version,
                {
                    "status": job.status,
                    "worker_token": None,
                    "updated_at": job.updated_at.isoformat(),
                    "snapshot_json": job.model_dump(mode="json"),
                },
            )
            await job_event(tx, job)
            if job.kind == "hyper_review":
                await review_progress(tx, job)

    async def lease_status(self, lease: JobLease) -> JobStatus | None:
        async with self.database.engine.connect() as connection:
            return await connection.scalar(
                select(jobs.c.status).where(
                    jobs.c.id == lease.job.id, jobs.c.worker_token == lease.token
                )
            )

    async def request_cancel(self, transaction: Transaction, job_id: str) -> Job:
        row = await job_row(transaction, job_id)
        job = Job.model_validate(row["snapshot_json"])
        if job.status not in {"queued", "running", "waiting_approval"}:
            return job
        status = "cancelling" if job.status == "running" else "cancelled"
        job = job.model_copy(
            update={
                "status": status,
                "version": job.version + 1,
                "updated_at": utc_now(),
            }
        )
        await transaction.update_versioned(
            jobs,
            job.id,
            row["version"],
            {
                "status": status,
                "updated_at": job.updated_at.isoformat(),
                "snapshot_json": job.model_dump(mode="json"),
            },
        )
        await supersede_approvals(transaction, job_id=job.id)
        await job_event(transaction, job)
        return job

    async def resume(
        self, job_id: str, request: JobResume, version: int, key: str
    ) -> MutationResult:
        if request.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree.", 422
            )

        async def queue(transaction: Transaction) -> MutationResult:
            row = await job_row(transaction, job_id)
            job = Job.model_validate(row["snapshot_json"])
            if job.version != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The job version changed.", 412)
            if job.status not in {"recovery_required", "failed"}:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Only interrupted or failed jobs can be resumed.",
                    409,
                )
            if job.kind == "installation":
                from zeekagent.modules.storage.internal.persistence.installation_jobs import (
                    require_installation_claim,
                )

                await require_installation_claim(transaction, str(row["payload_json"]["plan_id"]))
            states = (
                (
                    await transaction.connection.execute(
                        select(operations.c.status).where(operations.c.job_id == job_id)
                    )
                )
                .scalars()
                .all()
            )
            if any(state not in {"succeeded", "not_started"} for state in states):
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Reconcile unknown operations and do not resume aborted effects.",
                    409,
                )
            updated = job.model_copy(
                update={
                    "status": "queued",
                    "version": version + 1,
                    "updated_at": utc_now(),
                    "diagnostics": [],
                }
            )
            await transaction.update_versioned(
                jobs,
                job_id,
                version,
                {
                    "status": "queued",
                    "worker_token": None,
                    "updated_at": updated.updated_at.isoformat(),
                    "snapshot_json": updated.model_dump(mode="json"),
                },
            )
            await job_event(transaction, updated)
            return MutationResult(
                status_code=202,
                body=JobAccepted(
                    job_id=job.id, status="queued", links={"job": f"/api/v1/jobs/{job.id}"}
                ).model_dump(mode="json"),
                headers={"Location": f"/api/v1/jobs/{job.id}"},
            )

        return await self.database.mutate(
            "POST",
            f"/api/v1/jobs/{job_id}/resume",
            key,
            request.model_dump(mode="json"),
            queue,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def enqueue(
        self,
        kind: JobKind,
        path: str,
        key: str,
        request: dict[str, JsonValue],
        payload: dict[str, JsonValue],
        *,
        recovery_policy: Literal["restart", "reconcile"],
        run_id: str | None = None,
    ) -> MutationResult:
        async def create(transaction: Transaction) -> MutationResult:
            return await self.enqueue_in_transaction(
                transaction, kind, payload, recovery_policy=recovery_policy, run_id=run_id
            )

        return await self.database.mutate("POST", path, key, request, create)

    @staticmethod
    async def enqueue_in_transaction(
        transaction: Transaction,
        kind: JobKind,
        payload: dict[str, JsonValue],
        *,
        recovery_policy: Literal["restart", "reconcile"],
        run_id: str | None = None,
    ) -> MutationResult:
        if (
            run_id is not None
            and await transaction.connection.scalar(select(runs.c.id).where(runs.c.id == run_id))
            is None
        ):
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Run not found.", 404)
        now = utc_now()
        job = Job(id=new_id("job"), kind=kind, run_id=run_id, created_at=now, updated_at=now)
        ordinal = (
            int(
                await transaction.connection.scalar(
                    select(func.coalesce(func.max(jobs.c.ordinal), 0))
                )
                or 0
            )
            + 1
        )
        await transaction.connection.execute(
            insert(jobs).values(
                id=job.id,
                version=1,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
                ordinal=ordinal,
                kind=kind,
                status="queued",
                run_id=run_id,
                attempts=0,
                recovery_policy=recovery_policy,
                payload_json=payload,
                snapshot_json=job.model_dump(mode="json"),
            )
        )
        await job_event(transaction, job)
        location = "/api/v1/jobs/" + job.id
        return MutationResult(
            status_code=202,
            body=JobAccepted(job_id=job.id, status="queued", links={"job": location}).model_dump(
                mode="json"
            ),
            headers={"Location": location},
        )

    async def claim_next(
        self,
        supported: set[JobKind],
        *,
        exclude_ids: set[str] | None = None,
        created_before: datetime | None = None,
    ) -> JobLease | None:
        queued = select(jobs).where(jobs.c.status == "queued", jobs.c.kind.in_(supported))
        if supported.intersection(MODEL_JOBS):
            queued = queued.where(jobs.c.kind.not_in(MODEL_JOBS) | coordination_enabled())
        coordination = ("hyper_coordination", "hyper_review")
        if supported.intersection(coordination):
            other = jobs.alias("active_coordinator").c
            same_goal = (
                select(other.id)
                .where(
                    other.kind.in_(coordination),
                    other.status.in_(("running", "cancelling")),
                    other.payload_json["objective_id"].as_string()
                    == jobs.c.payload_json["objective_id"].as_string(),
                )
                .correlate(jobs)
                .exists()
            )
            queued = queued.where(jobs.c.kind.not_in(coordination) | ~same_goal)
        if created_before is not None:
            queued = queued.where(jobs.c.created_at <= created_before.isoformat())
        if "hyper_conversation" in supported:
            earlier = jobs.alias("earlier_chat_turn").c
            same_chat = (
                select(earlier.id)
                .where(
                    earlier.kind == "hyper_conversation",
                    earlier.ordinal < jobs.c.ordinal,
                    earlier.status.in_(("queued", "running", "cancelling")),
                    earlier.payload_json["conversation_id"].as_string()
                    == jobs.c.payload_json["conversation_id"].as_string(),
                )
                .correlate(jobs)
                .exists()
            )
            queued = queued.where((jobs.c.kind != "hyper_conversation") | ~same_chat)
        if "session_title" in supported:
            # Spare slots allow overlap after the first claim. With one slot, only
            # a completed main output stream (not a private intent call) releases priority.
            limits = jobs.c.payload_json["configuration"]["limits"]
            single_model_slot = (
                func.coalesce(limits["concurrent_model_requests"].as_integer(), 10) <= 1
            )
            first_run_has_priority = (
                select(runs.c.id)
                .where(
                    runs.c.id == jobs.c.run_id,
                    (runs.c.status == "queued")
                    | (single_model_slot & runs.c.status.in_(["running", "cancelling"])),
                )
                .correlate(jobs)
                .exists()
            )
            main_output_completed = (
                select(attempts.c.id)
                .join(message_streams, message_streams.c.attempt_id == attempts.c.id)
                .join(invocations, invocations.c.id == attempts.c.invocation_id)
                .where(
                    attempts.c.run_id == jobs.c.run_id,
                    attempts.c.kind == "model",
                    attempts.c.status == "succeeded",
                    invocations.c.parent_id.is_(None),
                )
                .exists()
            )
            queued = queued.where(
                (jobs.c.kind != "session_title") | ~first_run_has_priority | main_output_completed
            )
        if exclude_ids:
            queued = queued.where(jobs.c.id.not_in(exclude_ids))
        async with self.database.engine.connect() as connection:
            if not await connection.scalar(select(queued.exists())):
                return None
        # Re-evaluate eligibility and priority under the writer before claiming.
        candidate = queued.order_by(jobs.c.ordinal).limit(1)
        async with self.database.transaction() as transaction:
            row = (await transaction.connection.execute(candidate)).mappings().one_or_none()
            if row is None:
                return None
            job = Job.model_validate(row["snapshot_json"])
            token = new_id("job-worker")
            job = job.model_copy(
                update={
                    "version": job.version + 1,
                    "updated_at": utc_now(),
                    "status": "running",
                    "attempts": job.attempts + 1,
                }
            )
            await transaction.update_versioned(
                jobs,
                job.id,
                row["version"],
                {
                    "status": job.status,
                    "updated_at": job.updated_at.isoformat(),
                    "attempts": job.attempts,
                    "worker_token": token,
                    "snapshot_json": job.model_dump(mode="json"),
                },
            )
            await job_event(transaction, job)
            return JobLease(job, row["payload_json"], token, row["recovery_policy"])

    async def finish(
        self,
        lease: JobLease,
        status: Literal["queued", "succeeded", "failed", "cancelled", "recovery_required"],
        *,
        result: JobResult | None = None,
        diagnostics: list[Diagnostic] | None = None,
        publish: JobPublisher | None = None,
    ) -> Job:
        async with self.database.transaction() as transaction:
            row = await job_row(transaction, lease.job.id)
            current = Job.model_validate(row["snapshot_json"])
            if row["worker_token"] != lease.token:
                raise JobLeaseLost()
            if current.status == status:
                # Compare the durable result. Publication may have used transient source material.
                stored = current.result.model_dump(mode="json") if current.result else None
                replayed = result.model_dump(mode="json") if result else None
                if replayed == stored:
                    return current
            if current.status not in {"running", "cancelling"}:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The job is no longer running.", 409
                )
            if current.status == "cancelling":
                status, result, publish = "cancelled", None, None
            value = current.model_dump(mode="json")
            value.update(
                version=current.version + 1,
                updated_at=utc_now(),
                status=status,
                result=result,
                diagnostics=diagnostics or [],
            )
            completed = Job.model_validate(value)
            if isinstance(result, (ExportJobResult, WorkspaceExportJobResult)):
                completed.artifact_ids = [result.artifact_id]
            if (
                publish is not None
                and completed.status == "succeeded"
                and completed.result is not None
            ):
                await publish(transaction, lease, completed.result)
            await transaction.update_versioned(
                jobs,
                current.id,
                current.version,
                {
                    "status": status,
                    "updated_at": completed.updated_at.isoformat(),
                    "snapshot_json": completed.model_dump(mode="json"),
                },
            )
            await job_event(transaction, completed)
            await supersede_approvals(transaction, job_id=current.id)
            return completed

    async def recover_interrupted(self) -> list[Job]:
        recovered = []
        async with self.database.transaction() as transaction:
            rows = (
                (
                    await transaction.connection.execute(
                        select(jobs)
                        .where(jobs.c.status.in_(["running", "cancelling"]))
                        .order_by(jobs.c.ordinal)
                    )
                )
                .mappings()
                .all()
            )
            for row in rows:
                job = Job.model_validate(row["snapshot_json"])
                status: JobStatus = (
                    "cancelled"
                    if job.status == "cancelling"
                    else "queued"
                    if row["recovery_policy"] == "restart"
                    else "recovery_required"
                )
                job = job.model_copy(
                    update={
                        "version": job.version + 1,
                        "updated_at": utc_now(),
                        "status": status,
                        "diagnostics": [
                            Diagnostic(
                                code="job_interrupted",
                                message="The previous worker stopped before confirming its result.",
                                severity="warning",
                            )
                        ],
                    }
                )
                await transaction.update_versioned(
                    jobs,
                    job.id,
                    row["version"],
                    {
                        "status": status,
                        "worker_token": None,
                        "updated_at": job.updated_at.isoformat(),
                        "snapshot_json": job.model_dump(mode="json"),
                    },
                )
                await job_event(transaction, job)
                recovered.append(job)
        return recovered
