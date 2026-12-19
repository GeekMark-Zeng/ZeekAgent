"""Reconcile due, active workspace profiles against local evidence without model or file access."""

import asyncio
import logging
from datetime import datetime

from sqlalchemy import case, func, literal, or_, select, tuple_, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.purpose_review import (
    live_claims,
    review_page,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.purpose_tables import (
    profile_checks,
    purpose_claims,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.report_sources import (
    registered_location,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    target_resolutions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.workspace_activity import (
    recent_activity,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain import serialization
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.workspace_profile import PROFILE_CHECK_INTERVAL as INTERVAL
from zeekagent.domain.workspace_profile import RECENT_WORK_PERIOD as ACTIVE
from zeekagent.domain.workspace_profile import label_key

logger = logging.getLogger(__name__)


async def record_activity(tx: Transaction, task: str, observed: datetime) -> None:
    w, ws, checks = work_items.c, workspaces.c, profile_checks.c
    owner = (
        await tx.connection.execute(
            select(ws.id, ws.location_epoch)
            .select_from(
                work_items.join(workspaces, ws.id == w.workspace_id).join(
                    target_resolutions, registered_location()
                )
            )
            .where(w.id == task, ws.archived_at.is_(None), ws.deleted_at.is_(None))
        )
    ).one_or_none()
    if owner is None:
        return
    stamp, deadline = observed.isoformat(), (observed + INTERVAL).isoformat()
    new_location = checks.location_epoch != owner.location_epoch
    reactivate = or_(
        new_location,
        checks.due_at.is_(None),
        checks.last_activity_at < (observed - ACTIVE).isoformat(),
    )
    scheduled = await tx.connection.scalar(
        insert(profile_checks)
        .values(
            workspace_id=owner.id,
            location_epoch=owner.location_epoch,
            last_activity_at=stamp,
            due_at=deadline,
        )
        .on_conflict_do_update(
            index_elements=[checks.workspace_id],
            set_={
                "location_epoch": owner.location_epoch,
                "last_activity_at": stamp,
                "due_at": case((reactivate, deadline), else_=checks.due_at),
                **{
                    k: case((new_location, None), else_=checks[k])
                    for k in (
                        "checked_at",
                        "checked_state",
                        "checked_revision",
                        "checked_source_id",
                    )
                },
            },
            where=new_location
            | checks.last_activity_at.is_(None)
            | (checks.last_activity_at < stamp),
        )
        .returning(checks.due_at)
    )
    if scheduled == deadline:
        tx.profile_schedule_changed = True


async def store_unworked(tx: Transaction, owners: list[RowMapping], now: datetime) -> None:
    ws, c = workspaces.c, profile_checks.c
    stamp = now.isoformat()
    evidence = (
        select(purpose_claims.c.report_id)
        .where(
            purpose_claims.c.workspace_id == ws.id,
            purpose_claims.c.location_epoch == ws.location_epoch,
        )
        .exists()
    )
    targets = select(
        ws.id, ws.location_epoch, ws.purpose_revision, literal(stamp), literal("unverified")
    ).where(
        tuple_(ws.id, ws.version).in_([(owner.id, owner.version) for owner in owners]),
        ~evidence,
        ws.archived_at.is_(None),
        ws.deleted_at.is_(None),
    )
    add = insert(profile_checks).from_select(
        ["workspace_id", "location_epoch", "checked_revision", "checked_at", "checked_state"],
        targets,
    )
    checked = list(
        await tx.connection.scalars(
            add.on_conflict_do_update(
                index_elements=[c.workspace_id],
                set_={
                    "checked_revision": add.excluded.checked_revision,
                    "checked_at": stamp,
                    "checked_state": "unverified",
                    "checked_source_id": None,
                },
                where=(
                    c.last_activity_at.is_(None)
                    & (c.location_epoch == add.excluded.location_epoch)
                    & (
                        c.checked_at.is_(None)
                        | (c.checked_at <= (now - INTERVAL).isoformat())
                        | (c.checked_revision != add.excluded.checked_revision)
                    )
                ),
            ).returning(c.workspace_id)
        )
    )
    if checked:
        await tx.append_event(
            EventDraft(
                type="configuration.changed",
                payload={
                    "resource_kind": "workspace_profile_checks",
                    "resource_id": "hyperagent",
                    "version": 1,
                    "workspace_ids": list(checked),
                    "config_digest": content_digest([stamp, *sorted(checked)]),
                },
            )
        )


async def assessment(
    conn: AsyncConnection, owner: RowMapping, now: datetime, on_lookup: bool
) -> dict[str, str | int | None]:
    sleeping: dict[str, str | int | None] = {"due_at": None}
    if owner.archived_at is not None or owner.deleted_at is not None:
        return sleeping
    cutoff = (now - ACTIVE).isoformat()
    if not on_lookup:
        if (
            owner.schedule_epoch != owner.location_epoch
            or not owner.last_activity_at
            or owner.last_activity_at < cutoff
        ):
            return sleeping
        recent = recent_activity(owner.id).subquery()
        if not await conn.scalar(
            select(recent.c.id).where(recent.c.occurred_at >= cutoff).limit(1)
        ):
            claims = live_claims(owner).subquery()
            if not await conn.scalar(
                select(claims.c.id).where(claims.c.reported_at >= cutoff).limit(1)
            ):
                return sleeping
    review = await review_page(conn, owner.id, 1, None)
    values: dict[str, str | int | None] = {
        "checked_at": now.isoformat(),
        "checked_revision": owner.purpose_revision,
        "checked_state": review.state,
        "checked_source_id": review.verified_source.id if review.verified_source else None,
        "due_at": None if on_lookup else (now + INTERVAL).isoformat(),
    }
    if owner.schedule_epoch != owner.location_epoch:
        values.update(location_epoch=owner.location_epoch, last_activity_at=None)
    return values


async def store_assessment(
    tx: Transaction, owner: RowMapping, values: dict[str, str | int | None]
) -> None:
    c, ws = profile_checks.c, workspaces.c
    current_owner = select(ws.id).where(ws.id == owner.id, ws.version == owner.version)
    if owner.workspace_id is None:
        changed = await tx.connection.scalar(
            insert(profile_checks)
            .from_select(
                ["workspace_id", *values],
                current_owner.add_columns(*(literal(v) for v in values.values())),
            )
            .on_conflict_do_nothing()
            .returning(c.workspace_id)
        )
    else:
        changed = await tx.connection.scalar(
            update(profile_checks)
            .where(
                c.workspace_id == owner.id,
                c.location_epoch == owner.schedule_epoch,
                c.last_activity_at == owner.last_activity_at,
                c.due_at == owner.due_at,
                c.checked_at == owner.checked_at,
                current_owner.exists(),
            )
            .values(**values)
            .returning(c.workspace_id)
        )
    if changed and "checked_at" in values:
        await tx.append_event(
            EventDraft(
                type="configuration.changed",
                payload={
                    "resource_kind": "workspace_profile",
                    "resource_id": owner.id,
                    "version": owner.version,
                    "config_digest": content_digest([owner.id, values["checked_at"]]),
                },
            )
        )


async def inspect_profiles(
    db: Database, now: datetime, *, dormant: list[str] | None = None
) -> float | None:
    c, ws = profile_checks.c, workspaces.c
    instant, cutoff = now.isoformat(), (now - ACTIVE).isoformat()
    async with db.engine.connect() as conn:
        await conn.exec_driver_sql("BEGIN")
        criteria = c.due_at <= instant
        if dormant is not None:
            criteria = (
                ws.id.in_(dormant)
                & ws.archived_at.is_(None)
                & ws.deleted_at.is_(None)
                & (
                    c.due_at.is_(None)
                    | (c.last_activity_at < cutoff)
                    | (c.location_epoch != ws.location_epoch)
                )
                & (
                    c.checked_at.is_(None)
                    | (c.checked_at <= (now - INTERVAL).isoformat())
                    | (c.checked_revision != ws.purpose_revision)
                    | (c.location_epoch != ws.location_epoch)
                )
            )
        has_claim = (
            select(purpose_claims.c.report_id)
            .where(
                purpose_claims.c.workspace_id == ws.id,
                purpose_claims.c.location_epoch == ws.location_epoch,
            )
            .exists()
        )
        candidates = (
            select(
                workspaces,
                c.workspace_id,
                c.location_epoch.label("schedule_epoch"),
                c.last_activity_at,
                c.due_at,
                c.checked_at,
                has_claim.label("has_claim"),
            )
            .join(
                profile_checks,
                c.workspace_id == ws.id,
                isouter=dormant is not None,
            )
            .where(criteria)
            .order_by(c.due_at, c.workspace_id)
            .limit(len(dormant) if dormant else 16)
        )
        rows = (await conn.execute(candidates)).mappings().all()
        if not rows:
            if dormant is not None:
                return None
            due = await conn.scalar(select(func.min(c.due_at)).where(c.due_at.is_not(None)))
            return max(0.0, (datetime.fromisoformat(due) - now).total_seconds()) if due else None
        unworked, assessed = [], []
        for owner in rows:
            if (
                dormant is not None
                and not owner.has_claim
                and owner.last_activity_at is None
                and (owner.schedule_epoch is None or owner.schedule_epoch == owner.location_epoch)
            ):
                unworked.append(owner)
            else:
                assessed.append((owner, await assessment(conn, owner, now, dormant is not None)))
    async with db.transaction() as tx:
        if unworked:
            await store_unworked(tx, unworked, now)
        for owner, values in assessed:
            await store_assessment(tx, owner, values)
    return 0.0


async def check_on_lookup(
    db: Database, reference: str, matches: list[HyperWorkspaceSummary]
) -> None:
    key = label_key(reference)
    # Exact identities and ordinary name/path hits do not depend on a workspace purpose.
    relevant = [
        w.id
        for w in matches
        if (w.recent_match or key in label_key(w.description))
        and key
        and all(key not in label_key(v) for v in (w.id, w.root_path, w.name, *w.aliases))
    ]
    if relevant:
        await inspect_profiles(db, serialization.utc_now(), dormant=relevant)


async def maintain_profiles(db: Database) -> None:
    wake = db.profile_queue_changed
    while True:
        wake.clear()
        delay = None
        try:
            async with db.maintenance.try_use(wake) as admitted:
                if admitted:
                    delay = await inspect_profiles(db, serialization.utc_now())
        except Exception:
            logger.exception("Could not reconcile due workspace profiles")
            delay = 30.0
        if delay == 0:
            await asyncio.sleep(0)
            continue
        try:
            await asyncio.wait_for(wake.wait(), min(delay, 3600) if delay is not None else None)
        except TimeoutError:
            pass
