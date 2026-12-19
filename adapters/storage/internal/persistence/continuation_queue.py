"""Persist admission and consumption of one exact continuation per Run."""

from contextlib import nullcontext
from typing import Any, Literal

from sqlalchemy import func, select, true, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.continuation_tables import run_continuations
from zeekagent.adapters.storage.internal.persistence.conversation_tables import messages
from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.adapters.storage.internal.persistence.history_queries import message_view
from zeekagent.adapters.storage.internal.persistence.run_queue import NEXT_CONTINUATIONS
from zeekagent.adapters.storage.internal.persistence.run_tables import run_inputs, runs
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, RunInput
from zeekagent.domain.serialization import new_id

c = run_continuations.c


async def continuation_inputs(tx: Transaction, run: Run) -> list[RunInput]:
    rows = await tx.connection.scalars(
        select(run_inputs.c.snapshot_json).where(
            run_inputs.c.run_id == run.id, run_inputs.c.id.in_(run.pending_input_ids)
        )
    )
    return [RunInput.model_validate(row) for row in rows]


async def latest_invocation_id(tx: Transaction, run: Run) -> str | None:
    owner: str | None = await tx.connection.scalar(
        select(invocations.c.id)
        .where(invocations.c.run_id == run.id, invocations.c.generation == run.generation)
        .order_by(invocations.c.ordinal.desc())
        .limit(1)
    )
    return owner


async def next_continuation(
    tx: Transaction, excluded: tuple[str, ...], allowed: ColumnElement[bool] | None
) -> RowMapping | None:
    # A successful claim admits only one run. Do not decode the other queued snapshots.
    query = NEXT_CONTINUATIONS if allowed is None else NEXT_CONTINUATIONS.where(allowed)
    result = await tx.connection.execute(query.limit(1), {"excluded": excluded})
    return result.mappings().one_or_none()


async def continuation_status(
    connection: AsyncConnection, run_id: str
) -> tuple[str | None, str | None]:
    marker = (
        await connection.execute(
            select(c.status, c.payload["approval_job_id"].as_string()).where(c.run_id == run_id)
        )
    ).one_or_none()
    return (marker[0], marker[1]) if marker else (None, None)


async def queue_continuation(
    tx: Transaction,
    run: Run,
    invocation_id: str,
    resume_values: dict[str, Any],
    *,
    internal: bool = False,
    workflow_step: bool = False,
    terminal_boundary: dict[str, Any] | None = None,
) -> None:
    """The caller verifies the native checkpoint, approvals and effect boundary in this tx."""
    if run.checkpoint_ref is None or run.checkpoint_sync != "confirmed":
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "Continuation requires a confirmed checkpoint.", 409
        )
    payload = {
        "dispatch_id": new_id("continuation"),
        "checkpoint_ref": run.checkpoint_ref.model_dump(mode="json"),
        "invocation_id": invocation_id,
        "generation": run.generation,
        "resume_values": resume_values,
        **({"terminal_recovery_boundary": terminal_boundary} if terminal_boundary else {}),
        **({"internal_task_wakeup": True} if internal else {}),
        **({"workflow_step": True} if workflow_step else {}),
    }
    statement = insert(run_continuations).values(run_id=run.id, status="queued", payload=payload)
    await tx.connection.execute(
        statement.on_conflict_do_update(
            index_elements=[c.run_id],
            set_={"status": "queued", "payload": statement.excluded.payload},
        )
    )
    tx.may_unblock_runs = True


async def decide_continuation(
    tx: Transaction, run_id: str, status: Literal["claimed", "blocked"]
) -> None:
    result = await tx.connection.scalar(
        update(run_continuations)
        .where(c.run_id == run_id, c.status == "queued")
        .values(status=status)
        .returning(c.run_id)
    )
    if result is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The queued continuation changed before pickup.", 409
        )


async def read_continuation(database: Database, run: Run) -> dict[str, Any] | None:
    """A normal start never queues behind unrelated business writers."""
    async with database.engine.connect() as connection:
        payload = await connection.scalar(
            select(c.payload)
            .join(runs, runs.c.id == c.run_id)
            .where(c.run_id == run.id, runs.c.generation == run.generation, c.status == "claimed")
        )
    if payload is None:
        return None
    if payload["generation"] < run.generation:
        # Steering may have advanced the generation after the claim.
        await consume_continuation(database, run, payload)
        return None
    if payload["generation"] != run.generation:
        raise ServiceError(
            ErrorCode.RUN_GENERATION_CONFLICT,
            "The continuation does not belong to this generation.",
            409,
            details={"recovery_required": True},
        )
    return dict(payload)


async def consume_continuation(
    database: Database,
    run: Run,
    payload: dict[str, Any],
    *,
    transaction: Transaction | None = None,
) -> None:
    """A late finalizer cannot retire a new dispatch, even at the same checkpoint."""
    statement = (
        update(run_continuations)
        .where(
            c.run_id == run.id,
            c.status == "claimed",
            c.payload["generation"].as_integer() == payload["generation"],
            c.payload["invocation_id"].as_string() == payload["invocation_id"],
            c.payload["dispatch_id"].as_string() == payload.get("dispatch_id"),
            select(runs.c.id)
            .where(runs.c.id == run.id, runs.c.generation == run.generation)
            .exists(),
        )
        .values(status="consumed")
    )
    if "dispatch_id" not in payload:
        # Compatibility with an already queued pre-upgrade continuation.
        statement = statement.where(
            c.payload["checkpoint_ref"]["checkpoint_id"].as_string()
            == payload["checkpoint_ref"]["checkpoint_id"]
        )
    scope = database.transaction() if transaction is None else nullcontext(transaction)
    async with scope as tx:
        await tx.connection.execute(statement)


async def invocation_advertisements(
    database: Database, session_id: str, invocation_id: str
) -> dict[str, dict[str, Any]]:
    """Project just the advertising audit, not historical model prompts, for a resumed owner."""
    import json

    from zeekagent.adapters.storage.internal.persistence.context_tables import contexts

    d = func.json_each(contexts.c.snapshot_json, "$.diagnostics").table_valued("value")
    async with database.engine.connect() as connection:
        rows = await connection.execute(
            select(
                contexts.c.attempt_id,
                func.json_extract(d.c.value, "$.details.tool_names"),
                func.json_extract(d.c.value, "$.details.execution_tool_names"),
                func.json_extract(d.c.value, "$.details.tools_parameter_present"),
                func.json_extract(d.c.value, "$.details.discoverable_tools"),
            )
            .select_from(contexts.join(d, true()))
            .where(
                contexts.c.session_id == session_id,
                contexts.c.invocation_id == invocation_id,
                func.json_extract(d.c.value, "$.code") == "context_token_estimate",
            )
        )

    def names(raw: str | None) -> tuple[str, ...]:
        if not raw:
            return ()
        items = json.loads(raw)
        return (
            tuple(item for item in items if isinstance(item, str))
            if isinstance(items, list)
            else ()
        )

    return {
        attempt: {
            "tool_names": names(native if native is not None else advertised),
            "projected_tools": native is not None,
            "tools_parameter_present": bool(present),
            "reduced_tool_view": extra is not None,
            "discoverable_tools": frozenset(names(extra)),
        }
        for attempt, advertised, native, present, extra in rows
    }


async def invocation_history(
    database: Database, session_id: str, invocation_id: str
) -> list[Message]:
    async with database.engine.connect() as connection:
        records = await connection.scalars(
            message_view(session_id, "assistant", invocation_id).where(
                messages.c.status == "completed", messages.c.attempt_id.is_not(None)
            )
        )
    return [Message.model_validate(record) for record in records]
