"""Seek pages of published notifications and version-specific, side-effect-free read receipts."""

from collections import defaultdict
from datetime import datetime

from pydantic import JsonValue
from sqlalchemy import case, func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.hyperagent.conversation_visibility import (
    goals_in_chat,
    require_visible_chat,
    retired_objective,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.directory import DirectoryCursor
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_summary import (
    EXECUTION_SUMMARY,
    available_sessions,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import signal
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_sources import (
    pending_subjects,
    resolve_sources,
    unread_notification,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.notification_preferences import (
    includes_stage_badge,
    read_preferences,
    update_preferences,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.objective_titles import (
    display_titles,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    notifications,
    objectives,
)
from zeekagent.adapters.storage.internal.persistence.restore_guard import GUARD_KEY
from zeekagent.adapters.storage.internal.persistence.tables import events, service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    MutationResult,
    Transaction,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventPosition
from zeekagent.domain.hyper_notifications import (
    HyperExecutionResult,
    HyperNotification,
    HyperNotificationMember,
    HyperNotificationPage,
    HyperNotificationPreferences,
    HyperNotificationPreferencesPatch,
    HyperNotificationRead,
    HyperNotificationReadReceipt,
    HyperNotificationSource,
    HyperNotificationSources,
)
from zeekagent.domain.serialization import canonical_json, utc_now

ROOT = "/api/v1/hyperagent/notifications"

# Earlier reports fenced goals but left their old published notices unmarked.
legacy_restore = (
    select(service_meta.c.key)
    .where(
        service_meta.c.key == GUARD_KEY,
        service_meta.c.value_json[("report", "coordination_review_digest")].as_string().is_(None),
    )
    .exists()
)


def missing() -> ServiceError:
    return ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination notification not found.", 404)


async def stage_previews(
    conn: AsyncConnection, stage_ids: list[str], now: datetime
) -> dict[str, list[HyperNotificationSource]]:
    n, stage = notifications.c, notifications.alias("stage")
    members = (
        select(
            n.id,
            n.batch_key,
            func.row_number().over(partition_by=n.batch_key, order_by=n.id).label("position"),
        )
        .join(stage, (stage.c.id == n.batch_key) & (stage.c.objective_id == n.objective_id))
        .where(n.batch_key.in_(stage_ids), n.purpose == "stage_result", n.status == "included")
        .subquery()
    )
    rows = (
        await conn.execute(
            select(members.c.id, members.c.batch_key)
            .where(members.c.position <= 3)
            .order_by(members.c.batch_key, members.c.position)
        )
    ).all()
    sources = await resolve_sources(conn, {"stage_result": [row.id for row in rows]}, now=now)
    previews: dict[str, list[HyperNotificationSource]] = defaultdict(list)
    for row in rows:
        member = sources.get(row.id)
        if member and member.source:
            previews[row.batch_key].append(member.source)
    return previews


class NotificationJournal:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def preferences(self) -> HyperNotificationPreferences:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await read_preferences(conn)

    async def configure(
        self, body: HyperNotificationPreferencesPatch, key: str, version: int
    ) -> MutationResult:
        return await update_preferences(self.database, body, key, version)

    async def page(
        self,
        objective: str | None,
        unread: bool,
        limit: int,
        cursor: str | None,
        include_reminder_count: bool = False,
        pending_only: bool = False,
        include_stage_previews: bool = False,
        include_execution_summaries: bool = False,
        conversation_id: str | None = None,
        include_event_position: bool = False,
    ) -> HyperNotificationPage:
        n, g = notifications.c, objectives.c
        filters: list[ColumnElement[bool]] = [~retired_objective(n.objective_id)]
        if objective is not None:
            filters.append(n.objective_id == objective)
        if not include_execution_summaries:
            filters.append(n.purpose.not_in((EXECUTION_SUMMARY, "milestone")))
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            if conversation_id is not None:
                await require_visible_chat(conn, conversation_id)
                filters.append(n.objective_id.in_(goals_in_chat(conversation_id)))
            now = utc_now()
            if pending_only:
                filters.append(n.id.in_(pending_subjects(now, objective)))
            unread_filter = unread_notification()
            restore = (
                await conn.execute(
                    select(
                        service_meta.c.value_json[
                            ("report", "coordination_review_digest")
                        ].as_string()
                    ).where(service_meta.c.key == GUARD_KEY)
                )
            ).first()
            legacy = restore is not None and restore[0] is None
            if legacy:
                # Older restores marked the parent goal and kept its notices published.
                current_goal = (
                    ~select(g.id)
                    .where(g.id == n.objective_id, g.review_required.is_(True))
                    .correlate(notifications)
                    .exists()
                )
                unread_filter &= current_goal
                if pending_only:
                    filters.append(current_goal)
            counts = (
                select(func.count().label("unread"))
                .select_from(notifications)
                .where(*filters, unread_filter)
            )
            quiet_stages = include_reminder_count and not await includes_stage_badge(conn)
            if quiet_stages:
                counts = counts.add_columns(
                    func.count().filter(n.purpose.not_in(("stage", "milestone"))).label("reminders")
                )
            if include_event_position:
                # Capture both components in the same read snapshot as the page,
                # including when the visible result set is empty.
                counts = counts.add_columns(
                    select(service_meta.c.value_json)
                    .where(service_meta.c.key == "event_epoch")
                    .scalar_subquery()
                    .label("database_epoch"),
                    select(func.max(events.c.sequence)).scalar_subquery().label("event_head"),
                )
            totals = (await conn.execute(counts)).mappings().one()
            position = (
                EventPosition(
                    database_epoch=totals["database_epoch"], sequence=totals["event_head"] or 0
                )
                if include_event_position
                else None
            )
            unread_count = int(totals["unread"])
            reminder_count = (
                int(totals.get("reminders", unread_count)) if include_reminder_count else None
            )
            if limit == 0:
                if cursor:
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST, "A count-only request does not take a cursor."
                    )
                return HyperNotificationPage(
                    items=[],
                    unread_count=unread_count,
                    reminder_count=reminder_count,
                    event_position=position,
                )
            cursor_scope: list[JsonValue] = [objective, unread]
            if pending_only:
                cursor_scope.append("pending")
            if include_execution_summaries:
                cursor_scope.append("execution_summary")
            if conversation_id is not None:
                cursor_scope.append({"conversation_id": conversation_id})
            scope = await DirectoryCursor.for_query(
                conn, "notifications", canonical_json(cursor_scope)
            )
            if unread:
                filters.append(unread_filter)
            elif restore is not None:
                filters.append(n.status.in_(("published", "restore_history")))
            else:
                # Preserve the published-only seek indexes on ordinary notification pages.
                filters.append(n.status == "published")
            if cursor:
                date, identity = scope.after(cursor).split("|", 1)
                filters.append(tuple_(n.created_at, n.id) < (date, identity))
            included = notifications.alias("included").c
            final_sources = (
                select(func.count())
                .where(
                    included.batch_key == n.id,
                    included.purpose == "stage_result",
                    included.status == "included",
                )
                .correlate(notifications)
                .scalar_subquery()
            )
            rows = (
                (
                    await conn.execute(
                        select(
                            n.id,
                            n.objective_id,
                            n.purpose,
                            n.subject_id,
                            n.semantic_revision,
                            n.read_revision,
                            n.created_at,
                            g.title,
                            (
                                (g.review_required & legacy)
                                | (
                                    g.review_required
                                    & n.purpose.in_((EXECUTION_SUMMARY, "milestone"))
                                )
                                | (n.status == "restore_history")
                            ).label("review_required"),
                            case(
                                (n.purpose == "final", final_sources),
                                else_=n.source_refs["count"].as_integer(),
                            ).label("members"),
                            case((n.purpose == EXECUTION_SUMMARY, n.source_refs["results"])).label(
                                "execution_results"
                            ),
                        )
                        .join(objectives, g.id == n.objective_id)
                        .where(*filters)
                        .order_by(n.created_at.desc(), n.id.desc())
                        .limit(limit + 1)
                    )
                )
                .mappings()
                .all()
            )
            groups: dict[str, list[str]] = defaultdict(list)
            for row in rows[:limit]:
                if not row.review_required:
                    groups[row.purpose].append(row.id)
            sources = await resolve_sources(conn, groups, now=now)
            report_groups = [*groups.get("stage", ()), *groups.get("final", ())]
            previews = (
                await stage_previews(conn, report_groups, now)
                if include_stage_previews and report_groups
                else {}
            )
            titles = await display_titles(conn, {r.objective_id: r.title for r in rows[:limit]})
            execution_summaries = {
                row.id: [
                    HyperExecutionResult.model_validate(result) for result in row.execution_results
                ]
                for row in rows[:limit]
                if row.purpose == EXECUTION_SUMMARY and not row.review_required
            }
            visible_sessions = await available_sessions(
                conn, (result for summary in execution_summaries.values() for result in summary)
            )
        items = []
        for row in rows[:limit]:
            member = sources.get(row.id)
            collective = row.purpose in {"final", "stage", EXECUTION_SUMMARY}
            state = member.state if member else "unavailable"
            if row.review_required:
                state = "review_required"
            elif collective:
                state = "recorded"
            items.append(
                HyperNotification.model_validate(
                    {
                        **{
                            k: row[k]
                            for k in (
                                "id",
                                "objective_id",
                                "purpose",
                                "subject_id",
                                "semantic_revision",
                                "read_revision",
                            )
                        },
                        "objective_title": titles[row.objective_id],
                        "published_at": row.created_at,
                        "state": state,
                        "source": member.source if member else None,
                        "stage_previews": previews.get(row.id, []),
                        "execution_summary": [
                            result
                            if (result.workspace_id, result.session_id) in visible_sessions
                            else result.model_copy(
                                update={"session_id": None, "verification_issue": None}
                            )
                            for result in execution_summaries.get(row.id, [])
                        ],
                        "source_count": (row.members or 0)
                        if collective
                        else int(bool(member and member.source)),
                    }
                )
            )
        return HyperNotificationPage(
            items=items,
            event_position=position,
            unread_count=unread_count,
            reminder_count=reminder_count,
            next_cursor=scope.encode(rows[limit - 1].created_at + "|" + rows[limit - 1].id)
            if len(rows) > limit
            else None,
        )

    async def sources(
        self, identity: str, limit: int, cursor: str | None
    ) -> HyperNotificationSources:
        n, g = notifications.c, objectives.c
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            parent = (
                await conn.execute(
                    select(
                        n.objective_id,
                        (
                            (g.review_required & legacy_restore) | (n.status == "restore_history")
                        ).label("review_required"),
                    )
                    .join(objectives, g.id == n.objective_id)
                    .where(
                        n.id == identity,
                        n.purpose.in_(("stage", "final")),
                        n.status.in_(("published", "restore_history")),
                        ~retired_objective(n.objective_id),
                    )
                )
            ).one_or_none()
            if not parent:
                raise missing()
            scope = await DirectoryCursor.for_query(conn, "notification_sources", identity)
            ids = list(
                await conn.scalars(
                    select(n.id)
                    .where(
                        n.objective_id == parent.objective_id,
                        n.purpose == "stage_result",
                        n.batch_key == identity,
                        n.status == "included",
                        n.id > scope.after(cursor),
                    )
                    .order_by(n.id)
                    .limit(limit + 1)
                )
            )
            found = (
                {}
                if parent.review_required
                else await resolve_sources(conn, {"stage_result": ids[:limit]})
            )
        return HyperNotificationSources(
            items=[
                found.get(i)
                or HyperNotificationMember(
                    id=i, state="review_required" if parent.review_required else "unavailable"
                )
                for i in ids[:limit]
            ],
            next_cursor=scope.encode(ids[limit - 1]) if len(ids) > limit else None,
        )

    async def read(self, identity: str, body: HyperNotificationRead, key: str) -> MutationResult:
        n = notifications.c

        async def acknowledge(tx: Transaction) -> MutationResult:
            row = (
                await tx.connection.execute(
                    select(n.objective_id, n.semantic_revision, n.read_revision).where(
                        n.id == identity,
                        n.status.in_(("published", "restore_history")),
                        ~retired_objective(n.objective_id),
                    )
                )
            ).one_or_none()
            if not row:
                raise missing()
            if row.semantic_revision != body.semantic_revision:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The notification has a newer business revision.",
                    409,
                )
            if row.read_revision < row.semantic_revision:
                await tx.connection.execute(
                    update(notifications)
                    .where(n.id == identity)
                    .values(
                        read_revision=row.semantic_revision,
                        version=n.version + 1,
                        updated_at=utc_now().isoformat(),
                    )
                )
                await signal(
                    tx,
                    "hyper.notification.changed",
                    row.objective_id,
                    identity,
                    row.semantic_revision,
                )
            receipt = HyperNotificationReadReceipt(
                notification_id=identity,
                objective_id=row.objective_id,
                read_revision=row.semantic_revision,
            )
            return MutationResult(status_code=200, body=receipt.model_dump(mode="json"))

        return await self.database.mutate(
            "POST",
            f"{ROOT}/{identity}/read",
            key,
            body.model_dump(mode="json"),
            acknowledge,
            expected_database_epoch=body.database_epoch,
        )
