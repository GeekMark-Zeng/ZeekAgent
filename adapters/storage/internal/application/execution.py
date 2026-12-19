"""Durable invocation and attempt identities, phase transitions, and final usage facts."""

from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import JsonValue
from sqlalchemy import insert, select

from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.application.task_answers import record_task_answer
from zeekagent.adapters.storage.internal.application.usage import append_usage
from zeekagent.adapters.storage.internal.persistence import execution_tables as tables
from zeekagent.adapters.storage.internal.persistence.agent_task_leases import (
    TaskLease,
    fenced_worker_error,
    lease_matches,
)
from zeekagent.adapters.storage.internal.persistence.continuation_queue import consume_continuation
from zeekagent.adapters.storage.internal.persistence.execution_repository import (
    execution_event,
    get_attempt,
    get_invocation,
    next_ordinal,
)
from zeekagent.adapters.storage.internal.persistence.run_repository import (
    RunInputBoundary,
    check_identity,
    run_event,
    run_record,
    run_row,
    save_run,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.execution import Attempt, Invocation
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.output_rates import ModelOutputPerformance
from zeekagent.domain.resources import ContentBlock, Message
from zeekagent.domain.runs import PhaseSummary, Run, RunConfiguration, Usage
from zeekagent.domain.serialization import new_id, utc_now


def require_running(run: Run | RunInputBoundary, generation: int) -> None:
    check_identity(run, generation=generation)
    if run.status != "running":
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The run is not dispatching work.", 409)


@dataclass(frozen=True)
class GraphAttempt:
    invocation_id: str
    attempt_id: str


type AttemptOutcome = Literal["succeeded", "failed", "cancelled"]
type InvocationOutcome = AttemptOutcome | Literal["waiting_input", "waiting_approval", "paused"]
type AttemptPublisher = Callable[[Transaction, Run, Invocation, Attempt], Awaitable[None]]


class ExecutionJournal:
    def __init__(
        self, database: Database, *, phase_clock: Callable[[], datetime] = utc_now
    ) -> None:
        self.database = database
        self.phase_clock = phase_clock

    async def open_graph(
        self, run: Run, configuration: RunConfiguration, resume: dict[str, Any] | None
    ) -> GraphAttempt:
        """Admit the root invocation and its attempt together, including after a resume."""
        workflow = configuration.workflow is not None
        async with self.database.transaction() as tx:
            if resume is not None:
                invocation = await self.reopen_invocation(
                    resume["invocation_id"], run.id, run.generation, transaction=tx
                )
                if invocation.parent_id is not None or invocation.kind != (
                    "workflow" if workflow else "main_agent"
                ):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The continuation does not identify the root invocation.",
                        409,
                        details={"recovery_required": True},
                    )
            elif workflow:
                invocation = await self.begin_invocation(
                    run.id, run.generation, "workflow-root", kind="workflow", transaction=tx
                )
                if invocation.status != "running":
                    invocation = await self.reopen_invocation(
                        invocation.id, run.id, run.generation, transaction=tx
                    )
            else:
                invocation = await self.begin_invocation(
                    run.id,
                    run.generation,
                    new_id("main"),
                    agent_ref=configuration.agent_ref,
                    model_ref=configuration.model_ref,
                    transaction=tx,
                )
            attempt = await self.begin_attempt(
                invocation.id,
                new_id("workflow-graph" if workflow else "graph"),
                kind="graph",
                transaction=tx,
            )
            return GraphAttempt(invocation.id, attempt.id)

    async def seal_graph(
        self,
        run: Run,
        graph: GraphAttempt,
        status: AttemptOutcome,
        *,
        invocation_status: InvocationOutcome | None,
        diagnostic: Diagnostic | None,
        resume: dict[str, Any] | None,
    ) -> None:
        """Only a child wait keeps the root invocation open across graph attempts."""
        async with self.database.transaction() as tx:
            attempt = await self.finish_attempt(
                graph.attempt_id, status, error=diagnostic, transaction=tx
            )
            if (attempt.kind, attempt.run_id, attempt.invocation_id) != (
                "graph",
                run.id,
                graph.invocation_id,
            ):
                raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Graph scope changed.", 409)
            if invocation_status is not None:
                await self.finish_invocation(graph.invocation_id, invocation_status, transaction=tx)
            if resume is not None:
                await consume_continuation(self.database, run, resume, transaction=tx)

    async def begin_invocation(
        self,
        run_id: str,
        generation: int,
        execution_key: str,
        *,
        kind: Literal["main_agent", "subagent", "command_check", "workflow"] = "main_agent",
        agent_ref: str | None = None,
        model_ref: str | None = None,
        parent_id: str | None = None,
        task_id: str | None = None,
        title: str | None = None,
        transaction: Transaction | None = None,
    ) -> Invocation:
        scope = self.database.transaction() if transaction is None else nullcontext(transaction)
        async with scope as transaction:
            run = run_record(await run_row(transaction.connection, run_id))
            value = await transaction.connection.scalar(
                select(tables.invocations.c.snapshot_json).where(
                    tables.invocations.c.run_id == run_id,
                    tables.invocations.c.execution_key == execution_key,
                )
            )
            if value is not None:
                existing = Invocation.model_validate(value)
                if (
                    existing.generation,
                    existing.kind,
                    existing.agent_ref,
                    existing.model_ref,
                    existing.parent_id,
                    existing.task_id,
                    existing.title,
                ) != (generation, kind, agent_ref, model_ref, parent_id, task_id, title):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "Invocation identity was reused.", 409
                    )
                return existing
            require_running(run, generation)
            parent = await get_invocation(transaction.connection, parent_id) if parent_id else None
            if parent is not None and (parent.run_id != run_id or parent.generation != generation):
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "The parent invocation has a different scope.", 422
                )
            now = utc_now()
            invocation = Invocation(
                id=new_id("invocation"),
                created_at=now,
                updated_at=now,
                run_id=run_id,
                parent_id=parent_id,
                kind=kind,
                agent_ref=agent_ref,
                model_ref=model_ref,
                task_id=task_id,
                title=title,
                depth=parent.depth + 1 if parent else 0,
                generation=generation,
                debug_capabilities=(
                    ["events", "state", "node_breakpoints"]
                    if kind == "workflow" and parent is None and run.workflow_version_id is not None
                    else ["events"]
                    if kind == "workflow"
                    else ["events", "context"]
                ),
            )
            await transaction.connection.execute(
                insert(tables.invocations).values(
                    ordinal=await next_ordinal(transaction, tables.invocations, run_id),
                    id=invocation.id,
                    version=1,
                    created_at=now.isoformat(),
                    updated_at=now.isoformat(),
                    run_id=run_id,
                    parent_id=parent_id,
                    execution_key=execution_key,
                    generation=generation,
                    status="running",
                    snapshot_json=invocation.model_dump(mode="json"),
                )
            )
            return invocation

    async def begin_attempt(
        self,
        invocation_id: str,
        execution_key: str,
        *,
        kind: Literal["graph", "model", "tool"],
        parent_attempt_id: str | None = None,
        model_ref: str | None = None,
        transaction: Transaction | None = None,
    ) -> Attempt:
        scope = self.database.transaction() if transaction is None else nullcontext(transaction)
        async with scope as transaction:
            return await self._start_attempt(
                transaction, invocation_id, execution_key, kind, parent_attempt_id, model_ref
            )

    async def cancel_model_start(
        self,
        invocation_id: str,
        execution_key: str,
        *,
        generation: int,
        parent_attempt_id: str | None,
        model_ref: str | None,
    ) -> None:
        """Audit cancellation before dispatch without publishing a context or assistant stream."""
        async with self.database.transaction() as transaction:
            await self._start_attempt(
                transaction,
                invocation_id,
                execution_key,
                "model",
                parent_attempt_id,
                model_ref,
                cancelled_generation=generation,
            )

    async def _start_attempt(
        self,
        transaction: Transaction,
        invocation_id: str,
        execution_key: str,
        kind: Literal["graph", "model", "tool"],
        parent_attempt_id: str | None,
        model_ref: str | None,
        *,
        cancelled_generation: int | None = None,
    ) -> Attempt:
        invocation = await get_invocation(transaction.connection, invocation_id)
        actual_model = model_ref or invocation.model_ref if kind == "model" else None
        if kind != "model" and model_ref is not None:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Only model attempts name a model.", 422)
        run = run_record(await run_row(transaction.connection, invocation.run_id))
        value = await transaction.connection.scalar(
            select(tables.attempts.c.snapshot_json).where(
                tables.attempts.c.run_id == run.id,
                tables.attempts.c.execution_key == execution_key,
            )
        )
        if value is not None:
            existing = Attempt.model_validate(value)
            if (
                existing.invocation_id,
                existing.kind,
                existing.parent_attempt_id,
                existing.model_ref,
            ) != (
                invocation_id,
                kind,
                parent_attempt_id,
                actual_model,
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "Attempt identity was reused.", 409
                )
            return existing
        if cancelled_generation is None:
            require_running(run, invocation.generation)
        else:
            # Only a terminal receipt may be added after cancellation. This path never
            # returns dispatch authority or changes an existing request with the same key.
            check_identity(run, generation=cancelled_generation)
            if (
                kind != "model"
                or invocation.generation != cancelled_generation
                or run.status not in ("running", "cancelling")
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The model request is no longer current.", 409
                )
        if invocation.status != "running":
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The invocation has stopped.", 409)
        if parent_attempt_id is not None:
            parent = await get_attempt(transaction.connection, parent_attempt_id)
            if parent.run_id != run.id:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "The parent attempt has a different run.", 422
                )
        number = 1 + int(
            await transaction.connection.scalar(
                select(tables.attempts.c.attempt_number)
                .where(
                    tables.attempts.c.run_id == run.id,
                    tables.attempts.c.invocation_id == invocation_id,
                    tables.attempts.c.kind == kind,
                )
                .order_by(tables.attempts.c.ordinal.desc())
                .limit(1)
            )
            or 0
        )
        now = utc_now()
        attempt = Attempt(
            id=new_id("attempt"),
            created_at=now,
            updated_at=now,
            run_id=run.id,
            invocation_id=invocation_id,
            kind=kind,
            attempt_number=number,
            parent_attempt_id=parent_attempt_id,
            model_ref=actual_model,
        )
        await transaction.connection.execute(
            insert(tables.attempts).values(
                ordinal=await next_ordinal(transaction, tables.attempts, run.id),
                id=attempt.id,
                version=1,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
                run_id=run.id,
                invocation_id=invocation_id,
                parent_attempt_id=parent_attempt_id,
                execution_key=execution_key,
                kind=kind,
                attempt_number=number,
                status="running",
                snapshot_json=attempt.model_dump(mode="json"),
            )
        )
        await execution_event(
            transaction,
            run,
            invocation,
            "attempt.started",
            {
                "attempt_id": attempt.id,
                "kind": kind,
                "attempt_number": number,
                "status": "running",
                "model_ref": actual_model,
            },
            attempt.id,
        )
        if cancelled_generation is not None:
            return await self.finish_attempt(
                attempt.id,
                "cancelled",
                error=Diagnostic(
                    code="model_cancelled",
                    severity="error",
                    message="The model request was cancelled during input capture.",
                ),
                transaction=transaction,
            )
        return attempt

    async def finish_attempt(
        self,
        attempt_id: str,
        status: Literal["succeeded", "failed", "cancelled"],
        *,
        usage: Usage | None = None,
        error: Diagnostic | None = None,
        output_performance: ModelOutputPerformance | None = None,
        transaction: Transaction | None = None,
        publish: AttemptPublisher | None = None,
    ) -> Attempt:
        scope = self.database.transaction() if transaction is None else nullcontext(transaction)
        async with scope as transaction:
            attempt = await get_attempt(transaction.connection, attempt_id)
            if output_performance is not None and attempt.kind != "model":
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Only model attempts record output performance.", 422
                )
            if attempt.status != "running":
                if (
                    attempt.status != status
                    or attempt.error != error
                    or attempt.output_performance != output_performance
                ):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "The attempt is already sealed.", 409
                    )
                existing = await transaction.connection.scalar(
                    select(tables.usage_records.c.usage_json).where(
                        tables.usage_records.c.attempt_id == attempt_id
                    )
                )
                expected = usage or Usage()
                if attempt.kind == "model" and Usage.model_validate(existing) != expected:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "Attempt usage is already sealed.", 409
                    )
                return attempt
            assert attempt.invocation_id is not None
            invocation = await get_invocation(transaction.connection, attempt.invocation_id)
            run = run_record(await run_row(transaction.connection, attempt.run_id))
            updated = attempt.model_copy(
                update={
                    "version": attempt.version + 1,
                    "updated_at": utc_now(),
                    "status": status,
                    "error": error,
                    "output_performance": output_performance,
                }
            )
            await transaction.update_versioned(
                tables.attempts,
                attempt_id,
                attempt.version,
                {
                    "updated_at": updated.updated_at.isoformat(),
                    "status": status,
                    "snapshot_json": updated.model_dump(mode="json"),
                },
            )
            if attempt.kind == "model":
                usage_id = new_id("usage")
                actual = usage or Usage()
                cumulative, own = await append_usage(
                    transaction.connection, run, invocation, actual
                )
                await transaction.connection.execute(
                    insert(tables.usage_records).values(
                        id=usage_id,
                        attempt_id=attempt_id,
                        run_id=run.id,
                        invocation_id=invocation.id,
                        model_ref=attempt.model_ref,
                        usage_json=actual.model_dump(mode="json"),
                    )
                )
                invocation = await self._save_invocation(
                    transaction, invocation.model_copy(update={"usage": own})
                )
                run = await save_run(transaction, run.model_copy(update={"usage": cumulative}))
                await execution_event(
                    transaction,
                    run,
                    invocation,
                    "token.usage",
                    {
                        "usage_record_id": usage_id,
                        "usage": actual.model_dump(mode="json"),
                        "cumulative": False,
                        "model_ref": attempt.model_ref,
                    },
                    attempt_id,
                )
            await execution_event(
                transaction,
                run,
                invocation,
                "attempt.finished",
                {
                    "attempt_id": attempt_id,
                    "kind": attempt.kind,
                    "attempt_number": attempt.attempt_number,
                    "status": status,
                },
                attempt_id,
            )
            if publish is not None:
                await publish(transaction, run, invocation, updated)
            return updated

    async def finish_tool(
        self,
        attempt_id: str,
        status: AttemptOutcome,
        *,
        run_id: str,
        invocation_id: str,
        agent_name: str | None,
        error: Diagnostic | None,
        result: ContentBlock | None,
        event: dict[str, JsonValue] | None,
    ) -> Message | None:
        """Commit the observed result and terminal events exactly when the attempt closes."""
        message: Message | None = None

        async def publish(
            tx: Transaction, run: Run, invocation: Invocation, attempt: Attempt
        ) -> None:
            nonlocal message
            if attempt.kind != "tool" or (run.id, invocation.id) != (run_id, invocation_id):
                raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Tool scope changed.", 409)
            if result is not None:
                message = await HistoryService(self.database).record_message(
                    tx,
                    run.session_id,
                    "tool",
                    [result],
                    turn_id=run.turn_id,
                    invocation_id=invocation.id,
                    attempt_id=attempt.id,
                    agent_name=agent_name,
                )
                await execution_event(
                    tx,
                    run,
                    invocation,
                    "message.completed",
                    {
                        "message_id": message.id,
                        "content_digest": message.content_digest,
                        "message_url": "/api/v1/messages/" + message.id,
                    },
                    attempt.id,
                )
            if event is not None:
                await execution_event(tx, run, invocation, "tool.execution", event, attempt.id)

        await self.finish_attempt(attempt_id, status, error=error, publish=publish)
        return message

    async def _save_invocation(self, transaction: Transaction, value: Invocation) -> Invocation:
        updated = value.model_copy(update={"version": value.version + 1, "updated_at": utc_now()})
        await transaction.update_versioned(
            tables.invocations,
            value.id,
            value.version,
            {
                "updated_at": updated.updated_at.isoformat(),
                "status": updated.status,
                "snapshot_json": updated.model_dump(mode="json"),
            },
        )
        return updated

    async def reopen_invocation(
        self,
        invocation_id: str,
        run_id: str,
        generation: int,
        *,
        transaction: Transaction | None = None,
    ) -> Invocation:
        scope = self.database.transaction() if transaction is None else nullcontext(transaction)
        async with scope as transaction:
            run = run_record(await run_row(transaction.connection, run_id))
            require_running(run, generation)
            invocation = await get_invocation(transaction.connection, invocation_id)
            if (invocation.run_id, invocation.generation) != (run_id, generation):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The invocation belongs to another execution line.",
                    409,
                )
            if await transaction.connection.scalar(
                select(tables.attempts.c.id)
                .where(
                    tables.attempts.c.run_id == invocation.run_id,
                    tables.attempts.c.invocation_id == invocation_id,
                    tables.attempts.c.status == "running",
                )
                .limit(1)
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Reconcile unfinished attempts before reopening the invocation.",
                    409,
                )
            return await self._save_invocation(
                transaction, invocation.model_copy(update={"status": "running", "summary": None})
            )

    async def finish_invocation(
        self,
        invocation_id: str,
        status: InvocationOutcome,
        summary: str | None = None,
        *,
        artifact_ids: list[str] | None = None,
        structured_result: dict[str, Any] | None = None,
        task_lease: TaskLease | None = None,
        transaction: Transaction | None = None,
    ) -> Invocation:
        scope = self.database.transaction() if transaction is None else nullcontext(transaction)
        async with scope as transaction:
            if task_lease is not None and not await lease_matches(
                transaction.connection, task_lease
            ):
                raise fenced_worker_error()
            invocation = await get_invocation(transaction.connection, invocation_id)
            if invocation.status in {"succeeded", "failed", "cancelled"}:
                if (
                    invocation.status != status
                    or invocation.summary != summary
                    or (artifact_ids is not None and invocation.artifact_ids != artifact_ids)
                    or (
                        structured_result is not None
                        and invocation.structured_result != structured_result
                    )
                ):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "The invocation is already sealed.", 409
                    )
                return invocation
            if (
                await transaction.connection.scalar(
                    select(tables.attempts.c.id)
                    .where(
                        tables.attempts.c.run_id == invocation.run_id,
                        tables.attempts.c.invocation_id == invocation_id,
                        tables.attempts.c.status == "running",
                    )
                    .limit(1)
                )
                is not None
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The invocation still has active attempts.", 409
                )
            completed = await self._save_invocation(
                transaction,
                invocation.model_copy(
                    update={
                        "status": status,
                        "summary": summary,
                        "structured_result": structured_result,
                        "artifact_ids": invocation.artifact_ids
                        if artifact_ids is None
                        else artifact_ids,
                    }
                ),
            )
            if completed.kind == "subagent" and completed.task_id and status == "succeeded":
                run = run_record(await run_row(transaction.connection, invocation.run_id))
                await record_task_answer(self.database, transaction, run, completed)
            return completed

    async def invocation_phase(
        self, invocation_id: str, run_id: str, generation: int, phase: PhaseSummary
    ) -> None:
        from zeekagent.adapters.storage.internal.application.phase_timings import (
            phase_timing,
            without_timing,
        )

        async with self.database.transaction() as transaction:
            run = run_record(await run_row(transaction.connection, run_id))
            require_running(run, generation)
            invocation = await get_invocation(transaction.connection, invocation_id)
            if (invocation.run_id, invocation.generation) != (run_id, generation):
                raise ServiceError(
                    ErrorCode.RUN_GENERATION_CONFLICT, "The phase belongs to another scope.", 409
                )
            phase = without_timing(phase).model_copy(update={"generation": generation})
            previous = next(
                (
                    item
                    for item in invocation.phases
                    if (item.phase, item.iteration) == (phase.phase, phase.iteration)
                ),
                None,
            )
            if previous is not None and without_timing(previous) == phase:
                return
            measured = await phase_timing(
                transaction.connection,
                run_id,
                generation,
                phase,
                previous,
                self.phase_clock(),
                invocation_id=invocation_id,
            )
            await self._save_invocation(
                transaction,
                invocation.model_copy(
                    update={
                        "phases": [
                            item
                            for item in invocation.phases
                            if (item.phase, item.iteration) != (phase.phase, phase.iteration)
                        ]
                        + [measured],
                    }
                ),
            )

    async def phase(
        self,
        run_id: str,
        generation: int,
        phase: PhaseSummary,
        *,
        policy_revision: int | None = None,
    ) -> Run:
        from zeekagent.adapters.storage.internal.application.phase_timings import (
            phase_timing,
            without_timing,
        )

        async with self.database.transaction() as transaction:
            run = run_record(await run_row(transaction.connection, run_id))
            require_running(run, generation)
            if policy_revision is not None and run.development_id:
                from zeekagent.adapters.storage.internal.persistence.development_repository import (
                    get_development,
                )

                development = await get_development(transaction.connection, run.development_id)
                current_revision = (
                    development.verification_policy.revision
                    if development.verification_policy
                    else 0
                )
                if current_revision != policy_revision:
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT,
                        "Verification policy changed before delivery.",
                        412,
                        details={"reason": "verification_policy_changed"},
                    )
            phase = without_timing(phase).model_copy(update={"generation": generation})
            previous = next(
                (
                    item
                    for item in run.phases
                    if (item.phase, item.generation or item.iteration + 1, item.iteration)
                    == (phase.phase, phase.generation, phase.iteration)
                ),
                None,
            )
            if previous is not None and without_timing(previous) == phase:
                return run
            phase = await phase_timing(
                transaction.connection, run_id, generation, phase, previous, self.phase_clock()
            )
            phases = [
                item
                for item in run.phases
                if (item.phase, item.generation or item.iteration + 1, item.iteration)
                != (phase.phase, phase.generation, phase.iteration)
            ]
            phases.append(phase)
            if run.phases == phases:
                return run
            updated = await save_run(transaction, run.model_copy(update={"phases": phases}))
            await run_event(
                transaction,
                updated,
                "phase.change",
                phase.model_dump(mode="json", exclude={"usage"}),
            )
            if updated.execution_limit:
                from zeekagent.adapters.storage.internal.persistence.hyperagent.milestones import (
                    publish_milestone,
                )

                await publish_milestone(transaction, updated, phase)
            return updated
