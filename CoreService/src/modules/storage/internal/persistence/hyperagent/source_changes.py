"""Persist a superseded source and page through only its actual, still-bound consumers."""

from sqlalchemy import and_, func, literal, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_tables import (
    consumptions,
    granted_outputs,
    publication_sources,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    handoffs,
    objectives,
    transitions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import Database, database_epoch

RECHECK = "recheck_handoff"
REVALIDATE = "revalidate_delivery"


async def record_replacement(
    connection: AsyncConnection, goal: str, revision: int, previous: str, replacement: str, now: str
) -> None:
    version = await connection.scalar(
        select(granted_outputs.c.publication_version).where(
            granted_outputs.c.handoff_id == previous
        )
    )
    if version is None:
        return
    await connection.execute(
        insert(transitions)
        .values(
            id=new_id("hchange"),
            objective_id=goal,
            scope_kind="handoff",
            scope_id=previous,
            cause_ref=replacement,
            expected_version=version,
            input_revision=revision,
            database_epoch=await database_epoch(connection),
            action=RECHECK,
            status="pending",
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing()
    )


async def reconcile_source_page(database: Database, page_size: int) -> bool:
    if page_size < 1:
        raise ValueError("A source propagation page must have space for at least one recipient.")
    t, w, a = transitions.c, work_items.c, assignments.c
    pending = (
        select(t.id)
        .join(objectives, objectives.c.id == t.objective_id)
        .where(
            t.action == RECHECK,
            t.status == "pending",
            t.input_revision == objectives.c.input_revision,
            objectives.c.intent == "active",
            ~objectives.c.review_required,
        )
        .order_by(t.created_at, t.id)
        .limit(1)
    )
    async with database.engine.connect() as connection:
        root = await connection.scalar(pending)
    if root is None:
        return False
    async with database.transaction() as tx:
        conn = tx.connection
        row = (
            await conn.execute(
                pending.with_only_columns(
                    t.scope_id, t.objective_id, t.input_revision, t.database_epoch
                ).where(t.id == root, t.database_epoch == await database_epoch(conn))
            )
        ).first()
        if not row:
            return False
        old, goal, revision, epoch = row
        direct = await conn.scalar(select(handoffs.c.recipient_item_id).where(handoffs.c.id == old))
        # A grant names one direct recipient. Process it first, then use the greatest recorded
        # indirect work-item ID as a keyset cursor. No new reader can adopt the superseded grant.
        covered = select(t.scope_id).where(t.action == REVALIDATE, t.cause_ref == old)
        readers = (
            select(w.id, w.version)
            .select_from(
                consumptions.join(runs, runs.c.turn_id == consumptions.c.turn_id)
                .join(assignments, and_(a.run_id == runs.c.id, a.generation == runs.c.generation))
                .join(work_items, w.id == a.work_item_id)
            )
            .where(
                w.objective_id == goal,
                w.input_revision == revision,
                w.management_state == "managed",
                w.intent != "stopped",
                a.status == "active",
                a.input_revision == revision,
                consumptions.c.session_id == w.session_id,
                runs.c.session_id == w.session_id,
            )
        )
        direct_read = (
            await conn.execute(
                readers.where(
                    w.id == direct,
                    consumptions.c.handoff_id == old,
                    ~covered.where(t.scope_id == direct).exists(),
                ).limit(1)
            )
        ).first()
        derived = (
            select(granted_outputs.c.handoff_id)
            .join(
                publication_sources,
                and_(
                    granted_outputs.c.publication_id == publication_sources.c.publication_id,
                    granted_outputs.c.publication_version
                    == publication_sources.c.publication_version,
                ),
            )
            .where(publication_sources.c.handoff_id == old)
        )
        cursor = (
            covered.with_only_columns(func.max(t.scope_id))
            .where(t.scope_id != direct)
            .scalar_subquery()
        )
        rows = [direct_read] if direct_read else []
        rows.extend(
            (
                await conn.execute(
                    readers.where(
                        w.id != direct,
                        w.id > func.coalesce(cursor, literal("")),
                        consumptions.c.handoff_id.in_(derived),
                    )
                    .distinct()
                    .order_by(w.id)
                    .limit(page_size + 1 - len(rows))
                )
            ).all()
        )
        now = utc_now().isoformat()
        if rows:
            await conn.execute(
                insert(transitions).on_conflict_do_nothing(),
                [
                    dict(
                        id=new_id("hchange"),
                        objective_id=goal,
                        scope_kind="work_item",
                        scope_id=item,
                        cause_ref=old,
                        expected_version=version,
                        input_revision=revision,
                        database_epoch=epoch,
                        action=REVALIDATE,
                        status="pending",
                        created_at=now,
                        updated_at=now,
                    )
                    for item, version in rows[:page_size]
                ],
            )
            await conn.execute(
                update(work_items)
                .where(
                    w.id.in_([identity for identity, _ in rows[:page_size]]),
                    w.dispatch_state != "awaiting_revalidation",
                )
                .values(
                    dispatch_state="awaiting_revalidation", version=w.version + 1, updated_at=now
                )
            )
        if len(rows) <= page_size:
            await conn.execute(
                update(transitions)
                .where(t.id == root)
                .values(status="accepted", updated_at=now, version=t.version + 1)
            )
        version = await conn.scalar(
            update(objectives)
            .where(objectives.c.id == goal)
            .values(updated_at=now, version=objectives.c.version + 1)
            .returning(objectives.c.version)
        )
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed", payload={"objective_id": goal, "version": version}
            )
        )
        if not rows and direct is not None:
            from zeekagent.modules.storage.internal.persistence.hyperagent.completion import (
                publish_completion,
            )

            await publish_completion(tx, direct)
        tx.may_unblock_runs = True
    return True
