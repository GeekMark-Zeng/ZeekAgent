"""Persist a superseded source and page through only its actual, still-bound consumers."""

from typing import Any

from sqlalchemy import and_, func, literal, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_membership import (
    retained_dependency,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import (
    consumptions,
    file_rules,
    granted_outputs,
    publication_sources,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    assignment_in_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    dependencies,
    handoffs,
    objectives,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import Database, database_epoch
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import new_id, utc_now

RECHECK = "recheck_handoff"
REVALIDATE = "revalidate_delivery"
HISTORY_KEY = "hyper_source_history_v1"


async def retain_pending_revalidation(
    connection: AsyncConnection,
    goal: str,
    previous: int,
    revision: int,
    items: set[str],
    epoch: str,
    now: str,
) -> None:
    """Keep the unfinished propagation page and its already queued consumers on the same change."""
    h, output, f, t = handoffs.c, granted_outputs.c, file_rules.c, transitions.c
    old_file = (
        select(h.id)
        .select_from(
            handoffs.join(granted_outputs, output.handoff_id == h.id).join(
                file_rules, f.id == output.rule_id
            )
        )
        .where(
            f.objective_id == goal,
            f.status == "active",
            f.version == output.rule_version,
            h.status == "superseded",
            h.dependency_id == retained_dependency(revision),
        )
    )
    page = (
        (t.scope_kind == "handoff")
        & (t.action == RECHECK)
        & old_file.where(h.id == t.scope_id, output.publication_version == t.expected_version)
        .correlate(transitions)
        .exists()
    )
    consumer = (
        (t.scope_kind == "work_item")
        & (t.action == REVALIDATE)
        & t.scope_id.in_(items)
        & old_file.where(h.id == t.cause_ref).correlate(transitions).exists()
    )
    await connection.execute(
        update(transitions)
        .where(
            t.objective_id == goal,
            t.input_revision == previous,
            t.database_epoch == epoch,
            t.status.in_(("pending", "held")),
            page | consumer,
        )
        .values(input_revision=revision, updated_at=now, version=t.version + 1)
    )


def replacement_record(
    goal: str, revision: int, previous: str, replacement: str, version: int, epoch: str, now: str
) -> dict[str, Any]:
    return dict(
        id=new_id("hchange"),
        objective_id=goal,
        scope_kind="handoff",
        scope_id=previous,
        cause_ref=replacement,
        expected_version=version,
        input_revision=revision,
        database_epoch=epoch,
        action=RECHECK,
        status="pending",
        created_at=now,
        updated_at=now,
    )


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
            **replacement_record(
                goal,
                revision,
                previous,
                replacement,
                version,
                await database_epoch(connection),
                now,
            )
        )
        .on_conflict_do_nothing()
    )


async def recover_source_history(database: Database, page_size: int) -> bool:
    """Recover replacements published by a release that did not yet journal them."""
    marker = select(service_meta.c.value_json).where(service_meta.c.key == HISTORY_KEY)
    async with database.engine.connect() as conn:
        if await conn.scalar(marker) == "complete":
            return False
    async with database.transaction() as tx:
        conn = tx.connection
        position = await conn.scalar(marker)
        if position == "complete":
            return False
        ids = list(
            await conn.scalars(
                select(handoffs.c.id)
                .where(
                    handoffs.c.status == "superseded",
                    handoffs.c.id > (position or ""),
                )
                .order_by(handoffs.c.id)
                .limit(page_size + 1)
            )
        )
        if ids:
            previous, current = granted_outputs, granted_outputs.alias("replacement_binding")
            successor = handoffs.alias("replacement_grant")
            g, t, d = objectives.c, transitions.c, dependencies.c
            records = await conn.execute(
                select(
                    g.id,
                    g.input_revision,
                    handoffs.c.id,
                    successor.c.id,
                    previous.c.publication_version,
                )
                .select_from(
                    handoffs.join(previous, previous.c.handoff_id == handoffs.c.id)
                    .join(dependencies, d.id == handoffs.c.dependency_id)
                    .join(objectives, g.id == d.objective_id)
                    .join(successor, successor.c.id == d.result_ref)
                    .join(current, current.c.handoff_id == successor.c.id)
                )
                .where(
                    handoffs.c.id.in_(ids[:page_size]),
                    successor.c.status == "active",
                    successor.c.dependency_id == d.id,
                    current.c.rule_id == previous.c.rule_id,
                    current.c.rule_version == previous.c.rule_version,
                    current.c.publication_id == previous.c.publication_id,
                    current.c.publication_version > previous.c.publication_version,
                    current.c.input_revision == g.input_revision,
                    previous.c.input_revision == g.input_revision,
                    ~select(t.id)
                    .where(
                        t.scope_kind == "handoff",
                        t.scope_id == handoffs.c.id,
                        t.action == RECHECK,
                        t.input_revision == g.input_revision,
                    )
                    .exists(),
                )
            )
            epoch, now = await database_epoch(conn), utc_now().isoformat()
            missing = [
                replacement_record(goal, revision, old, new, version, epoch, now)
                for goal, revision, old, new, version in records
            ]
            if missing:
                await conn.execute(insert(transitions).on_conflict_do_nothing(), missing)
                tx.may_unblock_runs = True
        more = len(ids) > page_size
        cursor = ids[page_size - 1] if more else "complete"
        await conn.execute(
            insert(service_meta)
            .values(key=HISTORY_KEY, value_json=cursor)
            .on_conflict_do_update(
                index_elements=[service_meta.c.key],
                set_={"value_json": cursor, "version": service_meta.c.version + 1},
            )
        )
        return more


async def reconcile_source_page(database: Database, page_size: int) -> bool:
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
                assignment_in_plan(revision),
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
            from zeekagent.adapters.storage.internal.persistence.hyperagent.completion import (
                publish_completion,
            )

            await publish_completion(tx, direct)
        tx.may_unblock_runs = True
    return True
