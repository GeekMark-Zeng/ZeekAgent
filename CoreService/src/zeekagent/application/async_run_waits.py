"""Queue service-owned task wakeups against the exact retained main checkpoint."""

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Interrupt
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.application.runs import RunService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import utc_now
from zeekagent.persistence.agent_task_lease_tables import agent_task_leases
from zeekagent.persistence.agent_task_repository import AgentTaskRepository
from zeekagent.persistence.agent_task_tables import agent_tasks
from zeekagent.persistence.continuation_tables import run_continuations
from zeekagent.persistence.mode_handoff_tables import mode_handoffs
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.restore_guard import pending_restored_runs
from zeekagent.persistence.run_repository import run_event, run_record, run_row, save_run
from zeekagent.persistence.transactions import Transaction


def task_interrupts(pending: Any) -> list[Interrupt[Any]]:
    return [
        item
        for _, channel, payload in pending or []
        if channel == "__interrupt__"
        for item in payload
        if isinstance(item, Interrupt)
        and isinstance(item.value, dict)
        and item.value.get("kind") == "agent_tasks_wait"
    ]


async def restore_internal_wait(
    runs: RunService, saver: BaseCheckpointSaver[Any], run_id: str
) -> bool:
    """Recover a committed native wait even if its public flag was not saved before exit."""
    run = await runs.get(run_id)
    configuration = await runs.configuration(run_id)
    if (
        (run.status not in {"recovery_required", "paused"})
        or configuration.collaboration_mode != "ultrabuild"
        or run.checkpoint_sync != "confirmed"
        or run.checkpoint_ref is None
    ):
        return False
    async with runs.database.engine.connect() as connection:
        if run_id in await pending_restored_runs(connection):
            return False
    saved = await saver.aget_tuple({"configurable": run.checkpoint_ref.model_dump()})
    if saved is None:
        return False
    waits = task_interrupts(saved.pending_writes)
    total = sum(
        len(payload)
        for _, channel, payload in saved.pending_writes or []
        if channel == "__interrupt__"
    )
    if not waits or len(waits) != total:
        return False
    values = saved.checkpoint["channel_values"]
    if (values.get("run_id"), values.get("generation"), values.get("config_digest")) != (
        run.id,
        run.generation,
        run.config_digest,
    ):
        return False
    if not run.awaiting_children:
        async with runs.database.transaction() as transaction:
            current = run_record(await run_row(transaction.connection, run_id))
            if current.version != run.version:
                return False
            await save_run(transaction, current.model_copy(update={"awaiting_children": True}))
    return True


async def require_known_effects(transaction: Transaction, run_id: str) -> None:
    """Only live child workers may retain running effects while main wakes independently."""
    connection = transaction.connection
    values = (
        await connection.execute(
            select(operations.c.id, operations.c.status, operations.c.snapshot_json).where(
                operations.c.run_id == run_id,
                operations.c.status.in_(["running", "unknown"]),
            )
        )
    ).all()
    for identifier, status, value in values:
        live = status == "running" and await connection.scalar(
            select(agent_tasks.c.id)
            .join(agent_task_leases, agent_task_leases.c.task_id == agent_tasks.c.id)
            .where(
                agent_tasks.c.run_id == run_id,
                agent_tasks.c.snapshot_json["status"].as_string() == "running",
                agent_tasks.c.snapshot_json["invocation_id"].as_string()
                == value.get("invocation_id"),
                agent_task_leases.c.owner.is_not(None),
                agent_task_leases.c.expires_at > utc_now().isoformat(),
            )
        )
        if not live:
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile uncertain effects before waking the coordinator.",
                409,
                details={"operation_id": identifier},
            )


async def mark_waiting(runs: RunService, run: Run) -> None:
    async with runs.database.transaction() as transaction:
        current = run_record(await run_row(transaction.connection, run.id))
        if current.status != "running" or current.generation != run.generation:
            return
        updated = await save_run(
            transaction, current.model_copy(update={"awaiting_children": True}), worker_owner=None
        )
        await run_event(
            transaction,
            updated,
            "run.status",
            {
                "status": updated.status,
                "version": updated.version,
                "reason": "Waiting for background task events.",
                "awaiting_children": True,
            },
        )


async def queue_task_wakeup(
    runs: RunService,
    saver: BaseCheckpointSaver[Any],
    run_id: str,
    *,
    recovering: bool = False,
) -> bool:
    current = await runs.get(run_id)
    if (
        not current.awaiting_children
        or current.status not in ({"recovery_required", "paused"} if recovering else {"running"})
        or current.checkpoint_ref is None
        or current.checkpoint_sync != "confirmed"
        or current.development_id is None
    ):
        return False
    reference = current.checkpoint_ref
    saved = await saver.aget_tuple({"configurable": reference.model_dump()})
    if saved is None:
        return False
    values = saved.checkpoint["channel_values"]
    if (values.get("run_id"), values.get("generation"), values.get("config_digest")) != (
        current.id,
        current.generation,
        current.config_digest,
    ):
        return False
    waits = task_interrupts(saved.pending_writes)
    if not waits:
        return False
    after = min(int(item.value.get("after_cursor", 0)) for item in waits)
    repository = AgentTaskRepository(runs.database, current.development_id)
    events = await repository.events(after, actionable=True)
    tasks = await repository.list()
    if (
        not recovering
        and not events["events"]
        and not current.pending_input_ids
        and any(task.status in {"running", "queued", "cancelling"} for task in tasks)
    ):
        return False
    async with runs.database.transaction() as transaction:
        row = await run_row(transaction.connection, current.id)
        run = run_record(row)
        if (
            run.generation != current.generation
            or run.checkpoint_ref != reference
            or not run.awaiting_children
            or run.status != current.status
            or await transaction.connection.scalar(
                select(mode_handoffs.c.id).where(
                    mode_handoffs.c.source_run_id == run.id,
                    mode_handoffs.c.status.not_in(["completed", "failed"]),
                )
            )
        ):
            return False
        if recovering:
            from zeekagent.application.run_continuations import reject_unknown_effects

            await reject_unknown_effects(transaction, run.id)
        else:
            await require_known_effects(transaction, run.id)
        previous = (
            (
                await transaction.connection.execute(
                    select(run_continuations).where(run_continuations.c.run_id == run.id)
                )
            )
            .mappings()
            .one_or_none()
        )
        if previous is not None and previous["status"] in {"queued", "claimed"}:
            return False
        invocation_id = values.get("invocation_id")
        if not isinstance(invocation_id, str):
            return False
        payload = {
            "checkpoint_ref": reference.model_dump(mode="json"),
            "invocation_id": invocation_id,
            "generation": run.generation,
            "resume_values": {item.id: {"task_events_available": True} for item in waits},
            "internal_task_wakeup": True,
        }
        await transaction.connection.execute(
            insert(run_continuations)
            .values(
                run_id=run.id,
                status="queued",
                payload=payload,
                active_origin_ms=previous["active_origin_ms"] if previous is not None else 0,
            )
            .on_conflict_do_update(
                index_elements=[run_continuations.c.run_id],
                set_={"status": "queued", "payload": payload},
            )
        )
        return True
