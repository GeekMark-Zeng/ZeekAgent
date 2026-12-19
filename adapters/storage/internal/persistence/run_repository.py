"""Transactional run projections and lifecycle invariants."""

from collections.abc import Sequence
from typing import Any, Literal, NamedTuple, Never

from pydantic import JsonValue
from sqlalchemy import Integer, bindparam, func, literal_column, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence import conversation_tables as history
from zeekagent.adapters.storage.internal.persistence import run_tables as tables
from zeekagent.adapters.storage.internal.persistence.approval_repository import supersede_approvals
from zeekagent.adapters.storage.internal.persistence.run_queue import (
    pending_run_queues as pending_run_queues,
)
from zeekagent.adapters.storage.internal.persistence.transactions import MutationResult, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft, EventName
from zeekagent.domain.runs import (
    TERMINAL_STATUSES,
    Run,
    RunAccepted,
    RunInput,
    RunQuestion,
    RunStatus,
)
from zeekagent.domain.serialization import utc_now
from zeekagent.ports.api.run_lifecycle import RunControlState

TRANSITIONS: dict[RunStatus, frozenset[str]] = {
    "queued": frozenset({"running", "cancelling"}),
    "running": frozenset(
        {
            "waiting_approval",
            "waiting_input",
            "paused",
            "cancelling",
            "succeeded",
            "failed",
            "recovery_required",
        }
    ),
    "waiting_approval": frozenset({"running", "cancelling", "recovery_required"}),
    "waiting_input": frozenset({"running", "cancelling", "recovery_required"}),
    "paused": frozenset({"running", "cancelling", "recovery_required"}),
    "cancelling": frozenset({"cancelled", "recovery_required"}),
    "recovery_required": frozenset(
        {"running", "paused", "waiting_input", "waiting_approval", "cancelling"}
    ),
    "cancelled": frozenset(),
    "failed": frozenset(),
    "succeeded": frozenset(),
}


_visible_runs = (
    select(tables.runs)
    .join(history.sessions, history.sessions.c.id == tables.runs.c.session_id)
    .outerjoin(history.workspaces, history.workspaces.c.id == history.sessions.c.workspace_id)
    .where(
        history.sessions.c.deleted_at.is_(None),
        or_(history.sessions.c.workspace_id.is_(None), history.workspaces.c.id.is_not(None)),
        history.workspaces.c.deleted_at.is_(None),
    )
)
_visible_run = _visible_runs.where(tables.runs.c.id == bindparam("run_id"))
visible_run_snapshots = _visible_runs.with_only_columns(
    tables.runs.c.id, tables.runs.c.snapshot_json
).subquery()


class RunInputBoundary(NamedTuple):
    version: int
    status: RunStatus
    generation: int
    pending: Literal["native", "addressed", "adoption"] | None


_input_boundary = _visible_run.with_only_columns(
    tables.runs.c.version,
    tables.runs.c.status,
    tables.runs.c.generation,
    func.json_array_length(tables.runs.c.snapshot_json, "$.pending_input_ids"),
    func.json_type(tables.runs.c.snapshot_json, "$.execution_limit") == "object",
    tables.runs.c.snapshot_json["pending_hyper_adoption"].as_string(),
)


async def read_input_boundary(
    connection: AsyncConnection, run_id: str, *, include_adoption: bool = True
) -> RunInputBoundary:
    """Read the visible owner and actionable guidance without decoding phase or usage history."""
    row = (await connection.execute(_input_boundary, {"run_id": run_id})).one_or_none()
    if row is None:
        await _missing_run(connection, run_id)
    version, status, generation, native, managed, adoption = row
    if native:
        return RunInputBoundary(version, status, generation, "native")
    if managed and status == "running":
        from zeekagent.adapters.storage.internal.persistence.hyperagent.input_delivery import (
            pending_input_scope,
        )

        # An addressed message becomes a native input only at the next owner boundary.
        # The same eligibility predicate drives both this check and actual consumption.
        if await pending_input_scope(connection, run_id):
            return RunInputBoundary(version, status, generation, "addressed")
    if include_adoption and adoption:
        from zeekagent.adapters.storage.internal.persistence.hyperagent.dispatch import (
            DispatchJournal,
        )

        current = run_record(await run_row(connection, run_id))
        if await DispatchJournal.live_ready(connection, current):
            return RunInputBoundary(version, status, generation, "adoption")
    return RunInputBoundary(version, status, generation, None)


_control_states = _visible_runs.with_only_columns(
    tables.runs.c.id,
    tables.runs.c.status,
    tables.runs.c.generation,
    select(1)
    .where(tables.run_inputs.c.run_id == tables.runs.c.id, tables.run_inputs.c.status == "pending")
    .exists(),
).where(tables.runs.c.id.in_(bindparam("identifiers", expanding=True)))


async def read_control_states(
    connection: AsyncConnection, identifiers: Sequence[str]
) -> dict[str, RunControlState]:
    """Poll visible execution state without loading snapshots or model/tool output."""
    rows = await connection.execute(_control_states, {"identifiers": identifiers})
    return {
        identifier: RunControlState(status, generation, has_pending)
        for identifier, status, generation, has_pending in rows
    }


async def run_row(connection: AsyncConnection, run_id: str) -> RowMapping:
    row = (await connection.execute(_visible_run, {"run_id": run_id})).mappings().one_or_none()
    if row is not None:
        return row
    await _missing_run(connection, run_id)


async def visible_run_owner(connection: AsyncConnection, run_id: str) -> str:
    query = _visible_run.with_only_columns(tables.runs.c.session_id)
    session_id = await connection.scalar(query, {"run_id": run_id})
    if session_id is None:
        await _missing_run(connection, run_id)
    return str(session_id)


async def _missing_run(connection: AsyncConnection, run_id: str) -> Never:
    from zeekagent.adapters.storage.internal.persistence.resource_scope import require_session

    # Preserve the owner-specific not-found response when a retained run is already hidden.
    owner = await connection.scalar(
        select(tables.runs.c.session_id).where(tables.runs.c.id == run_id)
    )
    if owner is not None:
        await require_session(connection, owner)
    raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Run not found.", 404)


def run_record(row: RowMapping) -> Run:
    return Run.model_validate(row["snapshot_json"])


async def read_run_collection(
    transaction: Transaction,
    run_id: str,
    collection: Literal["inputs", "questions"],
) -> list[dict[str, JsonValue]]:
    # SQLite serializes these inserts. At the same clock tick the random resource IDs
    # have no ordering semantics, and the admission events may have expired already.
    insertion = literal_column("rowid", Integer)
    if collection == "inputs":
        values = (
            await transaction.connection.execute(
                select(tables.run_inputs.c.snapshot_json)
                .where(
                    tables.run_inputs.c.run_id == run_id,
                )
                .order_by(tables.run_inputs.c.created_at, insertion)
            )
        ).scalars()
        return [RunInput.model_validate(value).model_dump(mode="json") for value in values]
    rows = (
        await transaction.connection.execute(
            select(tables.run_questions)
            .where(
                tables.run_questions.c.run_id == run_id,
            )
            .order_by(tables.run_questions.c.created_at, insertion)
        )
    ).mappings()
    return [RunQuestion.model_validate(dict(row)).model_dump(mode="json") for row in rows]


async def read_run(connection: AsyncConnection, run_id: str) -> Run:
    """Reconstruct missing stopped-run diagnostics from the current root execution."""
    from zeekagent.adapters.storage.internal.persistence.execution_tables import (
        attempts,
        invocations,
    )
    from zeekagent.domain.execution import Attempt

    run = run_record(await run_row(connection, run_id))
    if run.reason or run.status not in {"paused", "failed"}:
        return run
    snapshot = await connection.scalar(
        select(attempts.c.snapshot_json)
        .join(invocations, attempts.c.invocation_id == invocations.c.id)
        .where(
            attempts.c.run_id == run.id,
            attempts.c.kind == "graph",
            invocations.c.parent_id.is_(None),
            invocations.c.generation == run.generation,
        )
        .order_by(attempts.c.ordinal.desc())
        .limit(1)
    )
    if snapshot:
        attempt = Attempt.model_validate(snapshot)
        if attempt.status == "failed" and attempt.error:
            return run.model_copy(update={"reason": attempt.error.message})
    return run


def check_identity(
    run: Run | RunInputBoundary, *, version: int | None = None, generation: int | None = None
) -> None:
    if version is not None and run.version != version:
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT,
            "The run version changed.",
            412,
            details={"expected_version": version, "current_version": run.version},
        )
    if generation is not None and run.generation != generation:
        raise ServiceError(
            ErrorCode.RUN_GENERATION_CONFLICT,
            "The run generation changed.",
            409,
            details={"expected_generation": generation, "current_generation": run.generation},
        )


async def save_run(transaction: Transaction, run: Run, **columns: Any) -> Run:
    updated = run.model_copy(update={"version": run.version + 1, "updated_at": utc_now()})
    await transaction.update_versioned(
        tables.runs,
        run.id,
        run.version,
        {
            **columns,
            "status": updated.status,
            "generation": updated.generation,
            "snapshot_json": updated.model_dump(mode="json"),
            "updated_at": updated.updated_at.isoformat(),
        },
    )
    return updated


async def run_event(
    transaction: Transaction,
    run: Run,
    event_type: EventName,
    payload: dict[str, JsonValue],
    *,
    activity_subject: str | None = None,
) -> None:
    if event_type == "run.created" or (event_type == "run.status" and run.status == "cancelling"):
        # Native callers and HTTP callers share one post-commit signal.
        transaction.may_unblock_runs = True
    event = await transaction.append_event(
        EventDraft(
            type=event_type,
            session_id=run.session_id,
            turn_id=run.turn_id,
            run_id=run.id,
            generation=run.generation,
            payload=payload,
        )
    )
    if run.execution_limit is not None and activity_subject:
        from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_events import (
            report_event,
        )

        announced = await report_event(
            transaction,
            event,
            work_item_id=run.execution_limit.work_item_id,
            limit_id=run.execution_limit.id,
            status=run.status,
            version=run.version,
            subject=event_type,
            source_id=activity_subject,
        )
        if event_type == "run.finished" and run.status in ("succeeded", "failed", "cancelled"):
            from zeekagent.adapters.storage.internal.persistence.hyperagent import (
                workspace_delivery,
            )

            await workspace_delivery.publish_workspace_delivery(
                transaction, run, announce_reply=not announced
            )


def accepted(run: Run, *, harness_selection_applied: bool = False) -> MutationResult:
    body = RunAccepted(
        harness_selection_applied=harness_selection_applied,
        turn_id=run.turn_id,
        run_id=run.id,
        status=run.status,
        generation=run.generation,
        version=run.version,
        links={"run": f"/api/v1/runs/{run.id}", "events": f"/api/v1/events?run_id={run.id}"},
    )
    return MutationResult(
        status_code=202,
        body=body.model_dump(mode="json"),
        headers={"Location": body.links["run"], "ETag": f'"{run.version}"'},
    )


async def transition(
    transaction: Transaction,
    row: RowMapping,
    status: RunStatus,
    reason: str | None = None,
    *,
    worker_owner: str | None = None,
    elapsed_ms: int | None = None,
    clock_epoch: str | None = None,
    clock_last_ns: int | None = None,
    allow_terminal_recovery: bool = False,
) -> Run:
    run = run_record(row)
    if status not in TRANSITIONS[run.status] and not (
        allow_terminal_recovery
        and run.status in {"failed", "cancelled"}
        and status == "recovery_required"
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            f"Cannot transition a run from {run.status} to {status}.",
            409,
        )
    now = utc_now()
    elapsed = run.elapsed_ms if elapsed_ms is None else elapsed_ms
    terminal = status in TERMINAL_STATUSES
    if terminal:
        if run.pending_hyper_adoption:
            from zeekagent.adapters.storage.internal.persistence.hyperagent.adoptions import (
                expire_request,
            )

            run = await expire_request(transaction, run, "adoption_source_finished")
        retained_inputs = await reject_pending_inputs(
            transaction, run, preserve_steering=status == "failed"
        )
        await supersede_approvals(transaction, run_id=run.id)
        run = run.model_copy(
            update={"pending_input_ids": retained_inputs, "pending_approval_ids": []}
        )
    owns_slot = row["slot_session_id"] is not None or status == "running"
    updated = await save_run(
        transaction,
        run.model_copy(update={"status": status, "reason": reason, "elapsed_ms": elapsed}),
        active_since=now.isoformat() if status == "running" else None,
        worker_owner=worker_owner,
        clock_epoch=clock_epoch,
        clock_last_ns=clock_last_ns,
        slot_session_id=run.session_id if owns_slot and not terminal else None,
    )
    if (status == "running" and row["slot_session_id"] is None) or (terminal and owns_slot):
        await transaction.connection.execute(
            update(history.sessions)
            .where(history.sessions.c.id == run.session_id)
            .values(
                active_run_id=None if terminal else run.id,
                version=history.sessions.c.version + 1,
                updated_at=now.isoformat(),
            )
        )
    turn_status = {"succeeded": "completed", "failed": "failed", "cancelled": "cancelled"}.get(
        status, "active" if owns_slot else "queued"
    )
    await transaction.connection.execute(
        update(history.turns)
        .where(history.turns.c.id == run.turn_id)
        .values(status=turn_status, version=history.turns.c.version + 1, updated_at=now.isoformat())
    )
    await transaction.connection.execute(
        update(tables.graph_threads)
        .where(tables.graph_threads.c.thread_id == run.thread_id)
        .values(status=status)
    )
    await run_event(
        transaction,
        updated,
        "run.finished" if terminal else "run.status",
        {"status": status, "version": updated.version, "reason": reason},
        activity_subject=updated.id,
    )
    if run.status == "queued":
        # A title job waiting for its main run's first claim may now be eligible.
        transaction.may_unblock_jobs = True
    if terminal and owns_slot:
        transaction.may_unblock_runs = True
    return updated


async def reject_pending_inputs(
    transaction: Transaction, run: Run, *, preserve_steering: bool = False
) -> list[str]:
    """Keep valid undelivered guidance for explicit failed-checkpoint continuation."""
    values = (
        (
            await transaction.connection.execute(
                select(tables.run_inputs.c.snapshot_json).where(
                    tables.run_inputs.c.run_id == run.id, tables.run_inputs.c.status == "pending"
                )
            )
        )
        .scalars()
        .all()
    )
    now = utc_now()
    retained = []
    for value in values:
        item = RunInput.model_validate(value)
        if (
            preserve_steering
            and item.kind == "steer"
            and item.expected_generation == run.generation
        ):
            retained.append(item.id)
            continue
        updated = item.model_copy(
            update={
                "status": "rejected",
                "version": item.version + 1,
                "updated_at": now,
            }
        )
        await transaction.update_versioned(
            tables.run_inputs,
            item.id,
            item.version,
            {
                "status": "rejected",
                "updated_at": now.isoformat(),
                "snapshot_json": updated.model_dump(mode="json"),
            },
        )
        await run_event(
            transaction,
            run,
            "input.applied",
            {
                "input_id": item.id,
                "status": "rejected",
                "applied_generation": None,
            },
        )
    await transaction.connection.execute(
        update(tables.run_questions)
        .where(
            tables.run_questions.c.run_id == run.id,
            tables.run_questions.c.status.in_(["pending", "answer_received"]),
        )
        .values(
            status="cancelled",
            version=tables.run_questions.c.version + 1,
            updated_at=now.isoformat(),
        )
    )
    return retained
