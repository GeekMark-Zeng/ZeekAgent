"""Apply native workspace receipts after success or an explicit resumption of follow-up."""

from sqlalchemy import select, update

from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.storage.internal.persistence.hyperagent import (
    completion,
    handoff_publication,
    notice_batches,
    routing_delivery,
    source_evidence,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.optional_sources import has_optional
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_task_plan,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    objectives,
    transitions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)


async def publish_workspace_delivery(tx: Transaction, run: Run, *, announce_reply: bool) -> None:
    if not run.execution_limit:
        return
    if run.status != "succeeded":
        w, a = work_items.c, assignments.c
        if run.status in ("failed", "cancelled") and await tx.connection.scalar(
            select(w.id)
            .join(assignments, a.work_item_id == w.id)
            .where(
                w.id == run.execution_limit.work_item_id,
                a.run_id == run.id,
                a.generation == run.generation,
                a.status == "active",
                has_optional(w.objective_id),
            )
        ):
            await completion.publish_completion(tx, run.execution_limit.work_item_id)
        return
    current = await routing_delivery.settle_routing(tx, run)
    if current:
        await handoff_publication.publish_outputs(tx, run)
        await source_evidence.publish_evidence(tx, run)
    await notice_batches.record_workspace_reply(tx, run, announce=announce_reply)
    if current:
        await completion.publish_completion(tx, run.execution_limit.work_item_id)


async def settle_resumed_delivery(database: Database) -> bool:
    t, w, g, a = transitions.c, work_items.c, objectives.c, assignments.c
    next_receipt = (
        select(t.id, t.scope_id, t.cause_ref, t.database_epoch)
        .select_from(
            transitions.join(work_items, w.id == t.scope_id).join(
                objectives, g.id == w.objective_id
            )
        )
        .where(
            t.action == "settle_delivery",
            t.scope_kind == "work_item",
            t.status == "pending",
            t.objective_id == g.id,
            t.input_revision == w.input_revision,
            current_task_plan(),
            w.management_state == "managed",
            w.intent == "active",
            g.intent == "active",
        )
        .order_by(t.created_at, t.id)
        .limit(1)
    )
    async with database.engine.connect() as conn:
        receipt = await conn.scalar(next_receipt)
    if receipt is None:
        return False
    async with database.transaction() as tx:
        conn = tx.connection
        item = (
            await conn.execute(
                next_receipt.where(t.id == receipt, t.database_epoch == await database_epoch(conn))
            )
        ).first()
        if not item:
            return False
        data = await conn.scalar(
            select(runs.c.snapshot_json)
            .join(assignments, a.run_id == runs.c.id)
            .where(
                a.work_item_id == item.scope_id,
                a.status == "active",
                a.generation == runs.c.generation,
                runs.c.id == item.cause_ref,
                runs.c.status == "succeeded",
            )
        )
        await conn.execute(
            update(transitions)
            .where(t.id == receipt)
            .values(
                status="accepted" if data else "superseded",
                updated_at=utc_now().isoformat(),
                version=t.version + 1,
            )
        )
        if data:
            await publish_workspace_delivery(tx, Run.model_validate(data), announce_reply=True)
    return True
