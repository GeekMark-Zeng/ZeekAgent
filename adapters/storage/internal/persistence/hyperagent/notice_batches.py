"""Coalesce verified workspace replies within a durable, bounded publication window."""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import (
    reply_receipt,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import (
    notice_id,
    signal,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_sources import stage_sources
from zeekagent.adapters.storage.internal.persistence.hyperagent.profile_maintenance import (
    record_activity,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_task_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    notifications,
    objectives,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.events import EventDraft
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import new_id, utc_now

WINDOW = timedelta(seconds=1)
MAX_WAIT = timedelta(seconds=3)


async def record_workspace_reply(tx: Transaction, run: Run, *, announce: bool) -> None:
    limit = run.execution_limit
    if not limit or run.status != "succeeded":
        return
    conn = tx.connection
    a, w, g, r, n = assignments.c, work_items.c, objectives.c, runs.c, notifications.c
    row = (
        (
            await conn.execute(
                select(
                    r.id,
                    r.session_id,
                    r.turn_id,
                    r.generation,
                    w.objective_id,
                    w.input_revision,
                    w.workspace_id,
                )
                .select_from(
                    assignments.join(work_items, w.id == a.work_item_id)
                    .join(objectives, g.id == w.objective_id)
                    .join(runs, r.id == a.run_id)
                )
                .where(
                    w.id == limit.work_item_id,
                    a.run_id == run.id,
                    a.generation == run.generation,
                    a.run_limit_ref == limit.id,
                    a.status == "active",
                    w.session_id == run.session_id,
                    w.development_id == run.development_id,
                    w.management_state == "managed",
                    w.intent == "active",
                    g.intent == "active",
                    current_task_plan(),
                )
            )
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        return
    reply, _ = await reply_receipt(conn, row)
    if not reply or reply.verification_status == "incomplete" or reply.user_ended is True:
        return
    member = notice_id(
        row.objective_id,
        limit.work_item_id,
        run.id,
        run.generation,
        reply.message_id,
        reply.message_version,
        reply.message_digest,
    )
    if await conn.scalar(select(n.id).where(n.id == member)):
        return
    now = utc_now()
    moment = now.isoformat()
    # Once a deadline has arrived, later work starts a new batch even after a missed wake.
    open_batch = (
        await conn.execute(
            select(n.id, n.max_due_at)
            .where(
                n.objective_id == row.objective_id,
                n.purpose == "stage",
                n.status == "aggregating",
                n.due_at > moment,
            )
            .order_by(n.due_at, n.id)
            .limit(1)
        )
    ).first()
    if open_batch:
        batch = open_batch.id
        await conn.execute(
            update(notifications)
            .where(n.id == batch)
            .values(
                due_at=min((now + WINDOW).isoformat(), open_batch.max_due_at), updated_at=moment
            )
        )
    else:
        batch = new_id("hnotice")
        await conn.execute(
            insert(notifications).values(
                id=batch,
                objective_id=row.objective_id,
                purpose="stage",
                subject_kind="objective",
                subject_id=row.objective_id,
                priority=0,
                source_refs={},
                batch_key=batch,
                first_received_at=moment,
                due_at=(now + WINDOW).isoformat(),
                max_due_at=(now + MAX_WAIT).isoformat(),
                semantic_revision=1,
                status="aggregating",
                created_at=moment,
                updated_at=moment,
            )
        )
    await conn.execute(
        insert(notifications).values(
            id=member,
            objective_id=row.objective_id,
            purpose="stage_result",
            subject_kind="message",
            subject_id=reply.message_id,
            priority=0,
            source_refs={
                "task_id": limit.work_item_id,
                "run_id": run.id,
                "generation": run.generation,
                "plan_revision": row.input_revision,
                "version": reply.message_version,
                "digest": reply.message_digest,
            },
            batch_key=batch,
            first_received_at=moment,
            due_at=moment,
            max_due_at=moment,
            semantic_revision=reply.message_version,
            status="staged",
            created_at=moment,
            updated_at=moment,
        )
    )
    tx.notification_schedule_changed = True
    await record_activity(tx, limit.work_item_id, now)
    if not announce:
        return
    await tx.append_event(
        EventDraft(
            type="hyper.task.changed",
            payload={
                "objective_id": row.objective_id,
                "workspace_id": row.workspace_id,
                "task_id": limit.work_item_id,
                "generation": run.generation,
                "run_status": "succeeded",
                "source_version": reply.message_version,
            },
        )
    )


async def include_current(
    tx: Transaction, scope: ColumnElement[Any], destination: str, now: str
) -> int:
    n = notifications.c
    valid = (
        stage_sources(current=True)
        .with_only_columns(n.id)
        .where(scope, n.purpose == "stage_result", n.status == "staged")
    )
    result = await tx.connection.execute(
        update(notifications)
        .where(n.id.in_(valid))
        .values(status="included", batch_key=destination, updated_at=now, version=n.version + 1)
    )
    return result.rowcount


async def supersede_stages(tx: Transaction, objective: str, now: str, final: str | None) -> None:
    n = notifications.c
    if final is not None:
        await include_current(tx, n.objective_id == objective, final, now)
    await tx.connection.execute(
        update(notifications)
        .where(n.objective_id == objective, n.status.in_(("aggregating", "staged")))
        .values(status="superseded", updated_at=now, version=n.version + 1)
    )


_next = (
    select(notifications.c.id, notifications.c.due_at)
    .where(notifications.c.status == "aggregating")
    .order_by(notifications.c.due_at, notifications.c.id)
    .limit(1)
)


async def publish_due(database: Database) -> float | None:
    async with database.engine.connect() as conn:
        candidate = (await conn.execute(_next)).first()
    if not candidate:
        return None
    delay = (datetime.fromisoformat(candidate.due_at) - utc_now()).total_seconds()
    if delay > 0:
        return delay
    n = notifications.c
    async with database.transaction() as tx:
        conn = tx.connection
        now = utc_now().isoformat()
        goal = await conn.scalar(
            select(n.objective_id).where(
                n.id == candidate.id, n.status == "aggregating", n.due_at <= now
            )
        )
        if goal:
            members = (
                n.batch_key == candidate.id,
                n.purpose == "stage_result",
                n.status == "staged",
            )
            count = await include_current(tx, n.batch_key == candidate.id, candidate.id, now)
            await conn.execute(
                update(notifications).where(*members).values(status="superseded", updated_at=now)
            )
            await conn.execute(
                update(notifications)
                .where(n.id == candidate.id)
                .values(
                    status="published" if count else "superseded",
                    created_at=now,
                    source_refs={"count": count or 0},
                    updated_at=now,
                    version=n.version + 1,
                )
            )
            if count:
                await signal(tx, "hyper.notification.published", goal, candidate.id, 1)
    return 0
