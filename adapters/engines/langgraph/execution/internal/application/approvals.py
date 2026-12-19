"""Durable review decisions with an optional transactional continuation admission hook."""

from collections.abc import Awaitable, Callable
from datetime import datetime

from pydantic import JsonValue
from sqlalchemy import insert, select

from zeekagent.adapters.engines.langgraph.execution.internal.application.grants import (
    create_grant,
    owner_scopes,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.approval_editing import (
    editable_review,
    reviewed_schema,
    validate_edited_arguments,
)
from zeekagent.adapters.storage.api.approval_repository import (
    approval_event,
    approval_query,
    due_reviews,
    finish_approval,
    read_approvals,
    retain_continuation,
)
from zeekagent.adapters.storage.api.approval_tables import approvals
from zeekagent.adapters.storage.api.job_tables import jobs
from zeekagent.adapters.storage.api.jobs import job_event, job_row
from zeekagent.adapters.storage.api.operation_recovery import operation_row
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.run_repository import (
    check_identity,
    run_record,
    run_row,
    save_run,
)
from zeekagent.adapters.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.domain.approvals import (
    Approval,
    ApprovalDecision,
    ApprovalDecisionResult,
    ApprovalPage,
    ApprovalStatus,
    GrantScope,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import Job
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import new_id, utc_now


async def get_approval(transaction: Transaction, identifier: str) -> Approval:
    value = await transaction.connection.scalar(
        select(approvals.c.snapshot_json).where(approvals.c.id == identifier)
    )
    if value is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Approval not found.", 404)
    return Approval.model_validate(value)


async def check_owner(
    transaction: Transaction, operation: Operation, *, creating: bool = False
) -> None:
    status: str | None
    if operation.run_id is not None:
        run = run_record(await run_row(transaction.connection, operation.run_id))
        check_identity(run, generation=operation.generation)
        status = run.status
    else:
        status = await transaction.connection.scalar(
            select(jobs.c.status).where(jobs.c.id == operation.job_id)
        )
    allowed = {"running"} if creating else {"running", "waiting_approval", "paused"}
    if status not in allowed:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The approval owner is not eligible for this decision.",
            409,
        )
    if operation.status != "not_started":
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "Only an unstarted operation can be reviewed.", 409
        )


async def remove_pending(transaction: Transaction, approval: Approval) -> None:
    if approval.run_id is not None:
        run = run_record(await run_row(transaction.connection, approval.run_id))
        await save_run(
            transaction,
            run.model_copy(
                update={
                    "pending_approval_ids": [
                        identifier
                        for identifier in run.pending_approval_ids
                        if identifier != approval.id
                    ],
                }
            ),
        )


async def expire_approvals(transaction: Transaction) -> int:
    now = utc_now()
    values = await transaction.connection.scalars(
        select(approvals.c.snapshot_json).where(due_reviews(now))
    )
    count = 0
    for value in values:
        approval = Approval.model_validate(value)
        if approval.expires_at is not None and approval.expires_at <= now:
            await finish_approval(transaction, approval, "expired")
            await remove_pending(transaction, approval)
            count += 1
    return count


class ApprovalService:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.paginator = Paginator(database)
        self.on_resolution: Callable[[Transaction, Approval], Awaitable[bool | str]] | None = None

    def route_decisions(
        self,
        *,
        runs: Callable[[Transaction, Approval], Awaitable[bool | str]],
        jobs: Callable[[Transaction, Approval], Awaitable[bool]],
    ) -> None:
        """Keep the continuation in the same transaction as the approved decision."""

        async def route(transaction: Transaction, approval: Approval) -> bool | str:
            if approval.job_id is not None:
                return await jobs(transaction, approval)
            return await runs(transaction, approval)

        self.on_resolution = route

    async def request(
        self,
        operation_id: str,
        *,
        high_risk: bool,
        grant_scopes: tuple[GrantScope, ...] = (),
        request_version: int = 1,
        expires_at: datetime | None = None,
        interrupt_ref: str | None = None,
    ) -> Approval:
        # Risk and offered scopes come from trusted evaluators, never a public creation API.
        async with self.database.transaction() as transaction:
            operation = Operation.model_validate(
                (await operation_row(transaction, operation_id))["snapshot_json"]
            )
            now = utc_now()
            review = editable_review.get()
            if review is not None and not review.matches(operation.run_id, operation.invocation_id):
                review = None
            if review is not None:
                request_version = review.request_version
            candidate = Approval(
                id=new_id("approval"),
                created_at=now,
                updated_at=now,
                operation_id=operation.id,
                run_id=operation.run_id,
                job_id=operation.job_id,
                generation=operation.generation if operation.run_id is not None else None,
                request_version=request_version,
                action_digest=operation.action_digest,
                normalized_action=operation.normalized_action,
                target=operation.target,
                high_risk=high_risk,
                allowed_grant_scopes=["none", *dict.fromkeys(grant_scopes)],
                expires_at=expires_at,
                interrupt_ref=interrupt_ref,
                allowed_decisions=["approve", "reject", "edit"]
                if review
                else ["approve", "reject"],
                editable_tool_name=review.tool_name if review else None,
                editable_args=review.arguments if review else None,
                argument_schema=reviewed_schema(review, operation) if review else None,
                edited_from_approval_id=review.edited_from if review else None,
            )
            existing = await transaction.connection.scalar(
                select(approvals.c.snapshot_json).where(
                    approvals.c.operation_id == operation_id,
                    approvals.c.request_version == request_version,
                )
            )
            if existing is not None:
                current = Approval.model_validate(existing)
                exclude = {
                    "id",
                    "version",
                    "created_at",
                    "updated_at",
                    "status",
                    "continuation_job_id",
                }
                if current.model_dump(exclude=exclude) != candidate.model_dump(exclude=exclude):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "The stable review request changed.", 409
                    )
                return current
            await check_owner(transaction, operation, creating=True)
            if expires_at is not None and expires_at <= now:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "The review request already expired.", 422
                )
            previous = (
                (
                    await transaction.connection.execute(
                        select(approvals.c.snapshot_json).where(
                            approvals.c.operation_id == operation_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            if any(
                Approval.model_validate(value).status in {"pending", "approved"}
                or Approval.model_validate(value).request_version >= request_version
                for value in previous
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "An existing review prevents this new request.",
                    409,
                )
            scopes = await owner_scopes(transaction, operation)
            if any(scope not in scopes for scope in grant_scopes):
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "A requested grant scope has no owner.", 422
                )
            await transaction.connection.execute(
                insert(approvals).values(
                    id=candidate.id,
                    version=1,
                    operation_id=operation.id,
                    request_version=request_version,
                    run_id=operation.run_id,
                    job_id=operation.job_id,
                    status="pending",
                    snapshot_json=candidate.model_dump(mode="json"),
                )
            )
            if operation.run_id is not None:
                run = run_record(await run_row(transaction.connection, operation.run_id))
                await save_run(
                    transaction,
                    run.model_copy(
                        update={"pending_approval_ids": [*run.pending_approval_ids, candidate.id]}
                    ),
                )
            else:
                assert operation.job_id is not None
                job = Job.model_validate(
                    (await job_row(transaction, operation.job_id))["snapshot_json"]
                )
                updated = job.model_copy(
                    update={
                        "version": job.version + 1,
                        "updated_at": now,
                        "approval_ids": [*job.approval_ids, candidate.id],
                    }
                )
                await transaction.update_versioned(
                    jobs,
                    job.id,
                    job.version,
                    {
                        "updated_at": now.isoformat(),
                        "snapshot_json": updated.model_dump(mode="json"),
                    },
                )
                await job_event(transaction, updated)
            await approval_event(transaction, candidate)
            return candidate

    async def expire(self) -> int:
        async with self.database.engine.connect() as connection:
            if not await connection.scalar(
                select(approvals.c.id).where(due_reviews(utc_now())).limit(1)
            ):
                return 0
        async with self.database.transaction() as transaction:
            return await expire_approvals(transaction)

    async def get(self, identifier: str) -> Approval:
        async with self.database.engine.connect() as connection:
            approval = await get_approval(Transaction(connection), identifier)
        if (
            approval.status != "pending"
            or approval.expires_at is None
            or approval.expires_at > utc_now()
        ):
            return approval
        async with self.database.transaction() as tx:
            current = await get_approval(tx, identifier)
            if (
                current.status == "pending"
                and current.expires_at is not None
                and current.expires_at <= utc_now()
            ):
                expired = await finish_approval(tx, current, "expired")
                await remove_pending(tx, current)
                return expired
            return current

    async def decide(
        self, identifier: str, request: ApprovalDecision, version: int, key: str
    ) -> MutationResult:
        path = f"/api/v1/approvals/{identifier}/decisions"
        semantics = request.model_dump(mode="json")
        headers = {"If-Match": f'"{version}"'}
        await self.expire()

        async def record(transaction: Transaction) -> MutationResult:
            approval = await get_approval(transaction, identifier)
            if approval.version != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The approval resource version changed.", 412
                )
            if (
                approval.status != "pending"
                or approval.request_version != request.expected_version
                or approval.action_digest != request.action_digest
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The review request is no longer current.", 409
                )
            if approval.expires_at is not None and approval.expires_at <= utc_now():
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The review request expired.", 409
                )
            if (
                request.decision not in approval.allowed_decisions
                or request.grant_scope not in approval.allowed_grant_scopes
            ):
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "The request does not offer that decision or grant scope.",
                    422,
                )
            operation = Operation.model_validate(
                (await operation_row(transaction, approval.operation_id))["snapshot_json"]
            )
            await check_owner(transaction, operation)
            if (operation.action_digest, operation.generation if operation.run_id else None) != (
                approval.action_digest,
                approval.generation,
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The reviewed action identity changed.", 409
                )
            grant = (
                await create_grant(transaction, operation, request.grant_scope)
                if request.grant_scope != "none"
                else None
            )
            if request.decision == "edit":
                assert request.edited_args is not None
                validate_edited_arguments(approval, request.edited_args)
            updated = await finish_approval(
                transaction,
                approval,
                "approved"
                if request.decision == "approve"
                else "superseded"
                if request.decision == "edit"
                else "rejected",
                semantics,
            )
            await remove_pending(transaction, approval)
            continuation = (
                await self.on_resolution(transaction, updated) if self.on_resolution else False
            )
            if isinstance(continuation, str):
                updated = await retain_continuation(transaction, updated, continuation)
            return MutationResult(
                status_code=200,
                body=ApprovalDecisionResult(
                    approval=updated,
                    grant_id=grant.id if grant else None,
                    resume_queued=continuation is True,
                ).model_dump(mode="json"),
            )

        return await self.database.mutate(
            "POST", path, key, semantics, record, semantic_headers=headers
        )

    async def list(
        self,
        *,
        run_id: str | None = None,
        job_id: str | None = None,
        status: ApprovalStatus | None = None,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> ApprovalPage:
        await self.expire()

        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            if run_id is not None:
                await run_row(transaction.connection, run_id)
            if (
                job_id is not None
                and await transaction.connection.scalar(
                    select(jobs.c.id).where(jobs.c.id == job_id)
                )
                is None
            ):
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Job not found.", 404)
            return await read_approvals(transaction, run_id, job_id, status)

        page = await self.paginator.page(
            approval_query(run_id, job_id, status),
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return ApprovalPage.model_validate(page.model_dump())
