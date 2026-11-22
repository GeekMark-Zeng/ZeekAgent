"""Admit and claim exact retained checkpoints without replaying an entire turn."""

from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert

from zeekagent.domain.approvals import Approval
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.run_resume import RunResume
from zeekagent.domain.runs import Run, RunInput
from zeekagent.modules.agent.api.runs import RunService
from zeekagent.modules.agent.internal.application.resume_signals import resolved_signals
from zeekagent.modules.storage.api import execution_tables as execution_tables
from zeekagent.modules.storage.api.approval_continuations import (
    register_review,
    require_review_owner,
)
from zeekagent.modules.storage.api.continuation_tables import run_continuations
from zeekagent.modules.storage.api.execution_repository import get_invocation
from zeekagent.modules.storage.api.operation_tables import operations
from zeekagent.modules.storage.api.restore_guard import pending_restored_runs, release_restored_run
from zeekagent.modules.storage.api.run_access import read_run_access
from zeekagent.modules.storage.api.run_queue import NEXT_CONTINUATIONS, ClaimClass
from zeekagent.modules.storage.api.run_repository import (
    accepted,
    check_identity,
    run_event,
    run_record,
    run_row,
    save_run,
)
from zeekagent.modules.storage.api.run_tables import run_inputs
from zeekagent.modules.storage.api.startup_recovery import startup_claim_permission
from zeekagent.modules.storage.api.transactions import MutationResult, Transaction


async def reject_unknown_effects(transaction: Transaction, run_id: str) -> None:
    unresolved = await transaction.connection.scalar(
        select(operations.c.id)
        .where(operations.c.run_id == run_id, operations.c.status.in_(["running", "unknown"]))
        .limit(1)
    )
    if unresolved is not None:
        raise ServiceError(
            ErrorCode.OPERATION_RESULT_UNKNOWN,
            "Reconcile every pending effect before resuming.",
            409,
            details={"operation_id": unresolved},
        )


class RunContinuationService:
    def __init__(self, runs: RunService, saver: BaseCheckpointSaver[Any]) -> None:
        self.runs, self.saver = runs, saver
        self.database = runs.database

    async def resume(
        self,
        identifier: str,
        request: RunResume,
        version: int,
        key: str,
        *,
        explicit: bool = True,
        guard: Callable[[Transaction], Awaitable[None]] | None = None,
    ) -> MutationResult:
        if request.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree.", 422
            )
        if request.action != "continue":
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Historical replay requires a validated file-impact preview.",
                503,
            )
        reference = request.checkpoint_ref
        config: Any = {
            "configurable": {
                "thread_id": reference.thread_id,
                "checkpoint_ns": reference.checkpoint_ns,
                "checkpoint_id": reference.checkpoint_id,
            }
        }
        saved = await self.saver.aget_tuple(config)
        terminal_boundary = None
        current = await self.runs.get(identifier)
        if current.status in {"failed", "cancelled"}:
            from zeekagent.modules.agent.internal.application.checkpoints import CheckpointService
            from zeekagent.modules.agent.internal.application.terminal_continuation import (
                inspect_terminal_files,
            )

            check_identity(current, version=version, generation=request.expected_generation)
            await CheckpointService(self.database, self.saver).owned(current, reference)
            latest = await self.saver.aget_tuple({"configurable": {"thread_id": current.thread_id}})
            if (
                latest is None
                or latest.config["configurable"]["checkpoint_id"] != reference.checkpoint_id
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Continue requires the latest retained checkpoint.",
                    409,
                )
            terminal_boundary = await inspect_terminal_files(self.runs, current)

        async def resume(transaction: Transaction) -> MutationResult:
            if guard is not None:
                await guard(transaction)
            return await self.admit(
                transaction, identifier, request, version, saved, explicit, terminal_boundary
            )

        return await self.database.mutate(
            "POST",
            f"/api/v1/runs/{identifier}/resume",
            key,
            request.model_dump(mode="json"),
            resume,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def admit(
        self,
        transaction: Transaction,
        identifier: str,
        request: RunResume,
        version: int,
        saved: Any,
        explicit: bool,
        terminal_boundary: dict[str, Any] | None = None,
        *,
        approval_job_id: str | None = None,
    ) -> MutationResult:
        reference = request.checkpoint_ref
        from zeekagent.modules.agent.internal.application.workflow_state_edits import (
            reject_pending_edit,
        )

        await reject_pending_edit(transaction, identifier)
        row = await run_row(transaction.connection, identifier)
        run = run_record(row)
        check_identity(run, version=version, generation=request.expected_generation)
        if run.execution_limit or run.execution_limit_ref:
            await read_run_access(transaction.connection, run.session_id, identifier)
        if not explicit and identifier in await pending_restored_runs(transaction.connection):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Restored runs require explicit continuation after external-effect review.",
                409,
            )
        if run.status not in {
            "paused",
            "recovery_required",
            "waiting_input",
            "waiting_approval",
            "failed",
            "cancelled",
        }:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The run is not waiting for continuation.", 409
            )
        if run.checkpoint_sync != "confirmed" or run.checkpoint_ref != reference:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Continue requires the last confirmed checkpoint.",
                409,
            )
        if saved is None:
            raise ServiceError(
                ErrorCode.CHECKPOINT_EXPIRED, "The checkpoint is no longer retained.", 410
            )
        values = saved.checkpoint["channel_values"]
        if (values.get("run_id"), values.get("generation"), values.get("config_digest")) != (
            run.id,
            run.generation,
            run.config_digest,
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Checkpoint identity does not match this execution line.",
                409,
            )
        signals = await resolved_signals(transaction, run, saved.pending_writes)
        if request.resume_values and request.resume_values != signals:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Resume values must match saved business answers.",
                403,
            )
        if run.pending_input_ids and not signals:
            inputs = [
                RunInput.model_validate(value)
                for value in (
                    await transaction.connection.scalars(
                        select(run_inputs.c.snapshot_json).where(
                            run_inputs.c.id.in_(run.pending_input_ids)
                        )
                    )
                ).all()
            ]
            if {item.id for item in inputs} != set(run.pending_input_ids) or any(
                item.kind != "steer"
                or item.run_id != run.id
                or item.expected_generation != run.generation
                or item.status != "pending"
                for item in inputs
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Resolve pending graph inputs before continuation.",
                    409,
                )
        if run.pending_approval_ids:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Resolve pending graph inputs before continuation.",
                409,
            )
        await reject_unknown_effects(transaction, run.id)
        if run.status in {"failed", "cancelled"}:
            if not explicit or terminal_boundary is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Terminal runs require explicit recovery checks.",
                    409,
                )
            from zeekagent.modules.agent.internal.application.terminal_continuation import (
                reopen_terminal_run,
            )
            from zeekagent.modules.storage.api.checkpoint_retention import require_checkpoint

            await require_checkpoint(transaction.connection, reference)
            run = await reopen_terminal_run(self.runs, transaction, run, terminal_boundary)
        existing_row = (
            (
                await transaction.connection.execute(
                    select(run_continuations).where(run_continuations.c.run_id == run.id)
                )
            )
            .mappings()
            .one_or_none()
        )
        existing = existing_row["status"] if existing_row is not None else None
        owner = existing_row["payload"].get("approval_job_id") if existing_row else None
        await require_review_owner(transaction, existing, owner, approval_job_id, explicit)
        if existing in {"queued", "claimed"} and run.status != "recovery_required":
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "A continuation is already pending.", 409
            )
        invocation_id = values.get("invocation_id")
        if not isinstance(invocation_id, str):
            invocation_id = await transaction.connection.scalar(
                select(execution_tables.invocations.c.id)
                .where(
                    execution_tables.invocations.c.run_id == run.id,
                    execution_tables.invocations.c.generation == run.generation,
                )
                .order_by(execution_tables.invocations.c.ordinal.desc())
                .limit(1)
            )
        if invocation_id is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The checkpoint has no invocation owner.", 409
            )
        invocation = await get_invocation(transaction.connection, invocation_id)
        if (
            invocation.run_id != run.id
            or invocation.generation != run.generation
            or invocation.kind != ("workflow" if run.workflow_version_id else "main_agent")
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The invocation is incompatible with this checkpoint.",
                409,
            )
        payload = {
            "checkpoint_ref": reference.model_dump(mode="json"),
            "invocation_id": invocation_id,
            "generation": run.generation,
            "resume_values": signals,
            **({"terminal_recovery_boundary": terminal_boundary} if terminal_boundary else {}),
            **({"internal_task_wakeup": True} if run.awaiting_children else {}),
        }
        await transaction.connection.execute(
            insert(run_continuations)
            .values(run_id=run.id, status="queued", payload=payload)
            .on_conflict_do_update(
                index_elements=[run_continuations.c.run_id],
                set_={
                    "status": "queued",
                    "payload": payload,
                },
            )
        )
        await release_restored_run(transaction.connection, identifier)
        updated = await save_run(transaction, run)
        await run_event(
            transaction,
            updated,
            "run.status",
            {
                "status": updated.status,
                "version": updated.version,
                "reason": "Checkpoint continuation accepted for dispatch.",
            },
            activity_subject=updated.id,
        )
        return accepted(updated)

    async def queue_approval(self, transaction: Transaction, approval: Approval) -> str | bool:
        from zeekagent.modules.agent.internal.application.checkpoints import checkpoint_key
        from zeekagent.modules.storage.api.jobs import JobService

        return await register_review(
            transaction, JobService(self.database), approval, checkpoint_key
        )

    async def queue_answered(self, identifier: str) -> bool:
        run = await self.runs.get(identifier)
        if run.status not in {"waiting_input", "waiting_approval"} or run.checkpoint_ref is None:
            return False
        if run.pending_approval_ids:
            return False
        if run.status == "waiting_approval":
            async with self.database.engine.connect() as connection:
                marker = await connection.scalar(
                    select(run_continuations.c.status).where(
                        run_continuations.c.run_id == identifier,
                    )
                )
            if marker == "approval_pending":
                return False
        try:
            await self.resume(
                run.id,
                RunResume(
                    expected_version=run.version,
                    expected_generation=run.generation,
                    action="continue",
                    checkpoint_ref=run.checkpoint_ref,
                ),
                run.version,
                f"answer:{run.id}:{run.version}",
                explicit=False,
            )
            return True
        except ServiceError as error:
            if error.code in {
                ErrorCode.DEPENDENCY_CONFLICT,
                ErrorCode.VERSION_CONFLICT,
                ErrorCode.OPERATION_RESULT_UNKNOWN,
            }:
                return False
            raise


async def claim_continuation(
    service: RunService, owner: str, excluded: tuple[str, ...], *, kind: ClaimClass = "any"
) -> Run | None:
    async with service.database.transaction() as transaction:
        allowed = await startup_claim_permission(
            service.database, service.claim_gate, transaction.connection, kind
        )
        query = NEXT_CONTINUATIONS if allowed is None else NEXT_CONTINUATIONS.where(allowed)
        rows = (
            (await transaction.connection.execute(query, {"excluded": excluded})).mappings().all()
        )
        for row in rows:
            run = run_record(row)
            internal = bool(row["internal_wakeup"])
            try:
                if internal:
                    from zeekagent.modules.agent.internal.application.async_run_waits import (
                        require_known_effects,
                    )

                    await require_known_effects(transaction, run.id)
                else:
                    await reject_unknown_effects(transaction, run.id)
            except ServiceError as error:
                if error.code != ErrorCode.OPERATION_RESULT_UNKNOWN:
                    raise
                await transaction.connection.execute(
                    update(run_continuations)
                    .where(
                        run_continuations.c.run_id == run.id,
                    )
                    .values(status="blocked")
                )
                if run.status != "recovery_required":
                    run = await service._transition(
                        transaction, row, "recovery_required", error.message
                    )
                await run_event(
                    transaction,
                    run,
                    "recovery.required",
                    {
                        "operation_ids": [str(error.details["operation_id"])],
                        "reason": error.message,
                        "available_actions": ["reconcile", "abort"],
                    },
                )
                continue
            await transaction.connection.execute(
                update(run_continuations)
                .where(run_continuations.c.run_id == run.id)
                .values(status="claimed")
            )
            await service.activate_development(transaction, row)
            if internal and run.status == "running":
                updated = await save_run(
                    transaction,
                    run.model_copy(update={"awaiting_children": False}),
                    worker_owner=owner,
                )
                await run_event(
                    transaction,
                    updated,
                    "run.status",
                    {
                        "status": updated.status,
                        "version": updated.version,
                        "reason": "Background task events are ready for coordination.",
                        "awaiting_children": False,
                    },
                )
                return updated
            if internal:
                run = await save_run(
                    transaction, run.model_copy(update={"awaiting_children": False})
                )
                row = await run_row(transaction.connection, run.id)
            return await service._transition(
                transaction,
                row,
                "running",
                "Resuming the confirmed checkpoint.",
                worker_owner=owner,
            )
        return None
