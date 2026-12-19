"""Settle changed prerequisites when the original run verifies the new inputs."""

from sqlalchemy import select, update

from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import (
    execution_report,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.prerequisite_reads import (
    unread_inputs,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_task_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_changes import REVALIDATE
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    objectives,
    plan_edges,
    plan_outcomes,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.task_queue import task_rows
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction, database_epoch
from zeekagent.domain.hyper_tasks import HyperTaskDetail
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import utc_now


async def settle_routing(tx: Transaction, run: Run) -> bool:
    limit = run.execution_limit
    if not limit:
        return False
    conn, t, w = tx.connection, transitions.c, work_items.c
    tickets = select(t.id).where(
        t.scope_kind == "work_item",
        t.scope_id == limit.work_item_id,
        t.action == REVALIDATE,
        t.cause_ref.startswith("dependency-review:"),
        t.status.in_(("pending", "held")),
    )
    if not await conn.scalar(tickets.limit(1)):
        return True
    row = (
        (
            await conn.execute(
                task_rows(details=True).where(
                    w.id == limit.work_item_id,
                    w.management_state == "managed",
                    w.intent == "active",
                    current_task_plan(),
                    objectives.c.intent == "active",
                    runs.c.id == run.id,
                    runs.c.generation == run.generation,
                    runs.c.status == "succeeded",
                    ~unsettled_work,
                    ~stale_execution_input(),
                    ~unmet_prerequisite(plan_outcomes.alias(), plan_edges, work_items),
                    ~unread_inputs(),
                )
            )
        )
        .mappings()
        .first()
    )
    if not row:
        return False
    task = HyperTaskDetail.model_validate(row)
    report = await execution_report(conn, task)
    if (
        not report
        or not report.verification_snapshot_id
        or not report.delivery
        or report.delivery.user_ended is not False
        or report.delivery.verification_status != "completed"
        or not report.checks
        or any(c.required and c.status != "passed" for c in report.checks)
    ):
        return False
    current = tickets.where(
        t.input_revision == task.input_revision,
        t.database_epoch == await database_epoch(conn),
        t.status == "pending",
    )
    now = utc_now().isoformat()
    updated = (
        await conn.scalars(
            update(transitions)
            .where(t.id.in_(current))
            .values(status="accepted", updated_at=now, version=t.version + 1)
            .returning(t.id)
        )
    ).all()
    if not updated:
        return False
    remaining = (
        select(t.id)
        .where(
            t.scope_id == w.id,
            t.action == REVALIDATE,
            t.input_revision == w.input_revision,
            t.status.in_(("pending", "held")),
        )
        .correlate(work_items)
        .exists()
    )
    await conn.execute(
        update(work_items)
        .where(w.id == limit.work_item_id, ~remaining)
        .values(dispatch_state="dispatched", updated_at=now, version=w.version + 1)
    )
    return True
