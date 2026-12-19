"""Apply native workspace receipts after success or an explicit resumption of follow-up."""

from sqlalchemy import and_, or_, select, update

from zeekagent.adapters.storage.internal.persistence.hyperagent import (
    completion,
    handoff_publication,
    notice_batches,
    routing_delivery,
    source_evidence,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.optional_sources import (
    RECHECK_COMPLETION,
    has_optional,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    RECHECK as RECHECK_PLAN,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    assignment_in_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_task_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    objectives,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)
from zeekagent.domain.runs import TERMINAL_STATUSES, Run
from zeekagent.domain.serialization import utc_now


async def publish_workspace_delivery(tx: Transaction, run: Run, *, announce_reply: bool) -> None:
    limit = run.execution_limit
    if not limit or run.status not in TERMINAL_STATUSES:
        return
    current = run.status == "succeeded" and await routing_delivery.settle_routing(tx, run)
    evidence_changed = False
    if current:
        await handoff_publication.publish_outputs(tx, run)
        evidence_changed = await source_evidence.publish_evidence(tx, run)
    if run.status == "succeeded":
        await notice_batches.record_workspace_reply(tx, run, announce=announce_reply)
    # A settled optional execution can unblock an already verified delivery even when the
    # workspace submitted no usable proof. Its status alone never supplies that proof.
    w, a = work_items.c, assignments.c
    check_acceptance = current or bool(
        await tx.connection.scalar(
            select(w.id)
            .join(assignments, a.work_item_id == w.id)
            .join(objectives, objectives.c.id == w.objective_id)
            .where(
                w.id == limit.work_item_id,
                w.session_id == run.session_id,
                w.input_revision == objectives.c.input_revision,
                assignment_in_plan(w.input_revision),
                a.run_id == run.id,
                a.generation == run.generation,
                a.run_limit_ref == limit.id,
                or_(
                    and_(a.status == "active", w.management_state == "managed"),
                    and_(a.status == "detached", w.management_state == "detached"),
                ),
                has_optional(w.objective_id),
            )
        )
    )
    await completion.publish_completion(
        tx, limit.work_item_id, evidence_changed=evidence_changed, check_acceptance=check_acceptance
    )


async def settle_resumed_delivery(database: Database) -> bool:
    t, w, g, a = transitions.c, work_items.c, objectives.c, assignments.c
    current = and_(t.input_revision == w.input_revision, current_task_plan(), g.intent == "active")
    awaiting_effect = (
        select(runs.c.id)
        .join(assignments, a.run_id == runs.c.id)
        .where(
            runs.c.id == t.cause_ref,
            a.work_item_id == w.id,
            a.status == "active",
            a.generation == t.expected_version,
            a.generation == runs.c.generation,
            runs.c.status == "succeeded",
            unsettled_work,
            assignment_in_plan(t.input_revision),
        )
        .correlate(work_items, transitions)
        .exists()
    )
    next_receipt = (
        select(
            t.id,
            t.scope_id,
            t.cause_ref,
            t.database_epoch,
            t.action,
            t.expected_version,
            t.input_revision,
            current.label("current_scope"),
            w.management_state,
            w.intent,
        )
        .select_from(
            transitions.join(work_items, w.id == t.scope_id).join(
                objectives, g.id == w.objective_id
            )
        )
        .where(
            t.action.in_(("settle_delivery", RECHECK_COMPLETION, RECHECK_PLAN)),
            t.scope_kind == "work_item",
            t.status == "pending",
            t.objective_id == g.id,
            ~and_(
                t.action == RECHECK_PLAN,
                current,
                w.management_state == "managed",
                w.intent == "active",
                awaiting_effect,
            ),
            or_(
                t.action.in_((RECHECK_COMPLETION, RECHECK_PLAN)),
                and_(current, w.management_state == "managed", w.intent == "active"),
            ),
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
        item = (await conn.execute(next_receipt.where(t.id == receipt))).first()
        if not item:
            return False
        same_epoch = item.database_epoch == await database_epoch(conn)
        recheck = (
            same_epoch
            and item.action == RECHECK_COMPLETION
            and item.current_scope
            and (item.management_state == "detached" or item.intent in ("paused", "stopped"))
        )
        data = None
        retained = item.action == RECHECK_PLAN
        if same_epoch and (
            item.action == "settle_delivery"
            or (
                retained
                and item.current_scope
                and item.management_state == "managed"
                and item.intent == "active"
            )
        ):
            candidate = (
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
            if retained:
                candidate = candidate.where(
                    a.generation == item.expected_version, assignment_in_plan(item.input_revision)
                )
            data = await conn.scalar(candidate)
        await conn.execute(
            update(transitions)
            .where(t.id == receipt)
            .values(
                status="accepted" if data or recheck else "superseded",
                updated_at=utc_now().isoformat(),
                version=t.version + 1,
            )
        )
        if data and retained:
            run = Run.model_validate(data)
            await handoff_publication.publish_outputs(tx, run)
            evidence_changed = await source_evidence.publish_evidence(tx, run)
            await completion.publish_completion(
                tx, item.scope_id, evidence_changed=evidence_changed
            )
        elif data:
            await publish_workspace_delivery(tx, Run.model_validate(data), announce_reply=True)
        elif recheck:
            await completion.publish_completion(tx, item.scope_id)
    return True
