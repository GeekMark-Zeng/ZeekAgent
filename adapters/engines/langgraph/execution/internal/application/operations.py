"""Journal executor-owned effects; recording an operation never authorizes its execution."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import JsonValue
from sqlalchemy import insert, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from zeekagent.adapters.engines.langgraph.execution.internal.application.operation_receipts import (
    ResolutionPreparation,
    prepare_resolution_artifacts,
    validate_resolution_receipt,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.approval_editing import (
    editable_review,
)
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.execution_tables import invocations
from zeekagent.adapters.storage.api.fork_anchors import invalidate_snapshot
from zeekagent.adapters.storage.api.job_tables import jobs
from zeekagent.adapters.storage.api.jobs import job_event, job_row
from zeekagent.adapters.storage.api.operation_recovery import (
    OperationRecoverySources,
    operation_row,
    publish_run_recovery_change,
)
from zeekagent.adapters.storage.api.operation_tables import (
    operation_resolutions,
    operations,
    retention_pins,
)
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.process_recovery import settle_reviewed_process
from zeekagent.adapters.storage.api.run_access import read_run_access
from zeekagent.adapters.storage.api.run_repository import (
    TRANSITIONS,
    check_identity,
    run_record,
    run_row,
    transition,
)
from zeekagent.adapters.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import Job
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.operations import (
    UNKNOWN_OPERATION_REASON,
    ExecutionContext,
    Operation,
    OperationPage,
    OperationResolution,
)
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.domain.tool_permissions import require_permission_epoch

from .....runtime.execution.internal.application.file_change_notifications import (
    notify_file_change,
)


@dataclass(frozen=True)
class OperationLease:
    operation: Operation
    token: str


async def save_operation(transaction: Transaction, current: Operation, **values: Any) -> Operation:
    token = values.pop("claim_token", None)
    updated = current.model_copy(
        update={**values, "version": current.version + 1, "updated_at": utc_now()}
    )
    await transaction.update_versioned(
        operations,
        current.id,
        current.version,
        {
            "status": updated.status,
            "snapshot_json": updated.model_dump(mode="json"),
            "claim_token": token,
        },
    )
    await notify_file_change(transaction, current, updated)
    return updated


class OperationService:
    def __init__(self, database: Database, artifacts: ArtifactService) -> None:
        self.database = database
        self.artifacts = artifacts
        self.paginator = Paginator(database)
        self.recovery = OperationRecoverySources(database)

    async def find_run_operation(self, run_id: str, logical_key: str) -> Operation | None:
        async with self.database.engine.connect() as connection:
            value = await connection.scalar(
                select(operations.c.snapshot_json).where(
                    operations.c.owner_key == f"run:{run_id}",
                    operations.c.logical_key == logical_key,
                )
            )
        return Operation.model_validate(value) if value is not None else None

    async def quarantine(self, identifier: str) -> None:
        async with self.database.transaction() as transaction:
            operation = Operation.model_validate(
                (await operation_row(transaction, identifier))["snapshot_json"]
            )
            if operation.status not in {"running", "unknown"}:
                return
            changed = operation.status == "running"
            if changed:
                operation = await save_operation(transaction, operation, status="unknown")
            await self._recover_owner(transaction, operation, changed=changed)

    async def _owner(self, transaction: Transaction, operation: Operation) -> int:
        if operation.run_id is not None:
            run = run_record(await run_row(transaction.connection, operation.run_id))
            check_identity(run, generation=operation.generation)
            if run.status != "running":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The operation owner is not running.", 409
                )
            if (
                operation.invocation_id is not None
                and await transaction.connection.scalar(
                    select(invocations.c.id).where(
                        invocations.c.id == operation.invocation_id,
                        invocations.c.run_id == operation.run_id,
                    )
                )
                is None
            ):
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "The invocation does not belong to this run.", 422
                )
            if run.execution_limit is not None or run.execution_limit_ref:
                _, authority = await read_run_access(transaction.connection, run.session_id, run.id)
                if authority:
                    return authority.permission_epoch
        else:
            status = await transaction.connection.scalar(
                select(jobs.c.status).where(jobs.c.id == operation.job_id)
            )
            if status is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Job not found.", 404)
            if status != "running":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The operation job is not running.", 409
                )
        return 0

    async def register(
        self,
        logical_key: str,
        action: dict[str, JsonValue],
        target: dict[str, JsonValue],
        context: ExecutionContext,
        *,
        run_id: str | None = None,
        job_id: str | None = None,
        generation: int | None = None,
        invocation_id: str | None = None,
    ) -> Operation:
        if not logical_key:
            raise ValueError("An operation requires a stable logical key.")
        digest = content_digest(
            {
                "action": action,
                "target": target,
                "execution_context": context.model_dump(mode="json"),
            }
        )
        now = utc_now()
        candidate = Operation(
            id=new_id("operation"),
            created_at=now,
            updated_at=now,
            run_id=run_id,
            job_id=job_id,
            generation=generation,
            invocation_id=invocation_id,
            normalized_action=action,
            target=target,
            action_digest=digest,
            execution_context=context,
        )
        review = editable_review.get()
        if review is not None and review.matches(run_id, invocation_id):
            candidate.edited_from_approval_id = review.edited_from
        owner_key = f"run:{run_id}" if run_id is not None else f"job:{job_id}"
        async with self.database.transaction() as transaction:
            existing = await transaction.connection.scalar(
                select(operations.c.snapshot_json).where(
                    operations.c.owner_key == owner_key,
                    operations.c.logical_key == logical_key,
                )
            )
            if existing is not None:
                operation = Operation.model_validate(existing)
                if (operation.action_digest, operation.generation, operation.invocation_id) != (
                    digest,
                    generation,
                    invocation_id,
                ):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The stable operation identity has different parameters.",
                        409,
                    )
                return operation
            candidate.permission_epoch = await self._owner(transaction, candidate)
            await transaction.connection.execute(
                insert(operations).values(
                    id=candidate.id,
                    version=1,
                    owner_key=owner_key,
                    logical_key=logical_key,
                    run_id=run_id,
                    job_id=job_id,
                    status="not_started",
                    snapshot_json=candidate.model_dump(mode="json"),
                )
            )
            return candidate

    async def get(self, identifier: str) -> Operation:
        async with self.database.transaction() as transaction:
            return Operation.model_validate(
                (await operation_row(transaction, identifier))["snapshot_json"]
            )

    async def record_start(
        self,
        identifier: str,
        version: int,
        *,
        authorize: Callable[[Transaction], Awaitable[None]] | None = None,
    ) -> OperationLease:
        # Only trusted executors call this after a separate current permission decision.
        async with self.database.transaction() as transaction:
            current = Operation.model_validate(
                (await operation_row(transaction, identifier))["snapshot_json"]
            )
            if current.version != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The operation version changed.", 412
                )
            if current.status != "not_started":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The operation cannot be dispatched again.", 409
                )
            require_permission_epoch(
                current.permission_epoch, await self._owner(transaction, current)
            )
            if authorize is not None:
                await authorize(transaction)
            token = new_id("effect_attempt")
            await invalidate_snapshot(transaction, current)
            return OperationLease(
                await save_operation(transaction, current, status="running", claim_token=token),
                token,
            )

    async def record_result(
        self,
        lease: OperationLease,
        status: Literal["succeeded", "failed", "unknown"],
        result: JsonValue,
    ) -> Operation:
        async with self.database.transaction() as transaction:
            row = await operation_row(transaction, lease.operation.id, owner_state=True)
            current = Operation.model_validate(row["snapshot_json"])
            if row["claim_token"] != lease.token:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The operation attempt is no longer current.",
                    409,
                )
            if current.status != "running":
                if current.status == status and current.result == result:
                    return current
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The recorded result conflicts with this observation.",
                    409,
                )
            updated = await save_operation(
                transaction, current, status=status, result=result, claim_token=lease.token
            )
            if row["run_state"] == "recovery_required":
                await publish_run_recovery_change(transaction, updated, "executor")
            return updated

    async def recover(self) -> int:
        async with self.database.transaction() as transaction:
            values = (
                (
                    await transaction.connection.execute(
                        select(operations.c.snapshot_json).where(
                            operations.c.status.in_(["running", "unknown"])
                        )
                    )
                )
                .scalars()
                .all()
            )
            changed = 0
            for value in values:
                operation = Operation.model_validate(value)
                interrupted = operation.status == "running"
                if interrupted:
                    operation = await save_operation(transaction, operation, status="unknown")
                    changed += 1
                await self._recover_owner(transaction, operation, changed=interrupted)
            return changed

    async def _recover_owner(
        self, transaction: Transaction, operation: Operation, *, changed: bool
    ) -> None:
        if operation.run_id is not None:
            row = await run_row(transaction.connection, operation.run_id)
            run = run_record(row)
            if run.status == "recovery_required" and changed:
                await publish_run_recovery_change(transaction, operation, "executor", run)
            if "recovery_required" in TRANSITIONS[run.status]:
                await transition(
                    transaction,
                    row,
                    "recovery_required",
                    UNKNOWN_OPERATION_REASON,
                )
        else:
            assert operation.job_id is not None
            row = await job_row(transaction, operation.job_id)
            job = Job.model_validate(row["snapshot_json"])
            if job.status in {"running", "cancelling", "queued", "waiting_approval"}:
                updated = job.model_copy(
                    update={
                        "version": job.version + 1,
                        "updated_at": utc_now(),
                        "status": "recovery_required",
                        "diagnostics": [
                            *job.diagnostics,
                            Diagnostic(
                                code="operation_result_unknown",
                                message="Reconcile this job's unknown operation before continuing.",
                                severity="warning",
                            ),
                        ],
                    }
                )
                await transaction.update_versioned(
                    jobs,
                    job.id,
                    job.version,
                    {
                        "status": updated.status,
                        "worker_token": None,
                        "updated_at": updated.updated_at.isoformat(),
                        "snapshot_json": updated.model_dump(mode="json"),
                    },
                )
                await job_event(transaction, updated)

    async def resolve(
        self, identifier: str, request: OperationResolution, version: int, key: str
    ) -> MutationResult:
        if request.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree.", 422
            )
        path = f"/api/v1/operations/{identifier}/resolutions"
        semantics = request.model_dump(mode="json")
        headers = {"If-Match": f'"{version}"'}
        prepared: ResolutionPreparation

        async def prepare() -> None:
            nonlocal prepared
            prepared = await prepare_resolution_artifacts(
                self.artifacts, await self.get(identifier), request
            )
            for artifact_id in request.evidence_artifact_ids:
                await self.artifacts.content(artifact_id)

        async def record(transaction: Transaction) -> MutationResult:
            current = Operation.model_validate(
                (await operation_row(transaction, identifier))["snapshot_json"]
            )
            if current.version != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The operation version changed.", 412
                )
            if current.status != "unknown" or current.action_digest != request.action_digest:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Only an unknown matching action can be reconciled.",
                    409,
                )
            result = await validate_resolution_receipt(transaction, current, request, prepared)
            resolution_id = new_id("resolution")
            await transaction.connection.execute(
                insert(operation_resolutions).values(
                    id=resolution_id,
                    operation_id=identifier,
                    request_json=semantics,
                )
            )
            for artifact_id in set(request.evidence_artifact_ids) | prepared.artifacts.keys():
                await transaction.connection.execute(
                    sqlite_insert(retention_pins)
                    .values(
                        target_kind="artifact",
                        target_id=artifact_id,
                        owner_kind="operation_resolution",
                        owner_id=resolution_id,
                        reason="Explicit reconciliation evidence",
                    )
                    .on_conflict_do_nothing()
                )
            if prepared.files is not None:
                for snapshot_id in prepared.files.snapshots:
                    await transaction.connection.execute(
                        sqlite_insert(retention_pins)
                        .values(
                            target_kind="snapshot",
                            target_id=snapshot_id,
                            owner_kind="operation_resolution",
                            owner_id=resolution_id,
                            reason="Verified file receipt snapshot",
                        )
                        .on_conflict_do_nothing()
                    )
            status = {
                "confirmed_succeeded": "succeeded",
                "confirmed_not_executed": "not_started",
                "abort": "failed",
            }[request.outcome]
            updated = await save_operation(transaction, current, status=status, result=result)
            if updated.run_id is not None:
                await settle_reviewed_process(transaction, updated)
            await publish_run_recovery_change(transaction, updated, "user")
            return MutationResult(
                status_code=200,
                body=updated.model_dump(mode="json"),
                headers={"ETag": f'"{updated.version}"'},
            )

        return await self.database.mutate(
            "POST",
            path,
            key,
            semantics,
            record,
            semantic_headers=headers,
            prepare=prepare,
            expected_database_epoch=request.database_epoch,
        )

    async def list_run(
        self,
        run_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> OperationPage:
        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            await run_row(transaction.connection, run_id)
            return list(
                (
                    await transaction.connection.execute(
                        select(operations.c.snapshot_json)
                        .where(operations.c.run_id == run_id)
                        .order_by(operations.c.id)
                    )
                ).scalars()
            )

        page = await self.paginator.page(
            {"resource": "operations", "run_id": run_id},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return OperationPage.model_validate(page.model_dump())

    async def list_job(
        self,
        job_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> OperationPage:
        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            await job_row(transaction, job_id)
            return list(
                (
                    await transaction.connection.execute(
                        select(operations.c.snapshot_json)
                        .where(operations.c.job_id == job_id)
                        .order_by(operations.c.id)
                    )
                ).scalars()
            )

        page = await self.paginator.page(
            {"resource": "operations", "job_id": job_id},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return OperationPage.model_validate(page.model_dump())
