"""Read one current, attributable result per work item, without storing a second report body."""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from sqlalchemy import Select, and_, func, literal, select, tuple_, union_all
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyperagent import HyperWorkspaceActivity, HyperWorkspaceActivityPage
from zeekagent.domain.serialization import canonical_json, utc_now
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.notice_sources import stage_sources
from zeekagent.modules.storage.internal.persistence.hyperagent.report_sources import live_owner
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    notifications,
    plan_edges,
    plan_outcomes,
    target_resolutions,
    work_items,
    workspace_reports,
)
from zeekagent.modules.storage.internal.persistence.run_tables import runs


def recent_activity(
    workspace_id: str | None = None, query: str = "", *, task_ids: Sequence[str] | None = None
) -> Select[tuple[Any, ...]]:
    p, n, w, r, t = workspace_reports.c, notifications.c, work_items.c, runs.c, target_resolutions.c
    since = (utc_now() - timedelta(days=30)).isoformat()
    placement = and_(
        t.work_item_id == w.id,
        t.objective_id == w.objective_id,
        t.input_revision == w.input_revision,
        t.workspace["id"].as_string() == w.workspace_id,
        func.coalesce(t.workspace["location_epoch"].as_integer(), 1) == workspaces.c.location_epoch,
    )
    owner = (
        w.objective_id,
        w.id.label("task_id"),
        w.workspace_id,
        w.session_id,
        r.id.label("run_id"),
        r.generation,
    )
    reports = (
        live_owner()
        .join(target_resolutions, placement)
        .join(
            workspace_reports,
            and_(
                p.work_item_id == w.id,
                p.objective_id == w.objective_id,
                p.run_id == r.id,
                p.generation == r.generation,
            ),
        )
        .where(
            p.kind == "result",
            p.created_at >= since,
            ~stale_execution_input(),
            ~unmet_prerequisite(plan_outcomes, plan_edges, work_items),
        )
        .with_only_columns(
            p.id,
            literal("report").label("kind"),
            p.version,
            p.content_digest.label("digest"),
            *owner,
            p.created_at.label("occurred_at"),
            p.summary,
            literal(1).label("priority"),
        )
    )
    deliveries = (
        stage_sources(current=True)
        .join(target_resolutions, placement)
        .where(
            n.purpose == "stage_result",
            n.status.in_(("staged", "included")),
            n.first_received_at >= since,
        )
        .with_only_columns(
            n.subject_id.label("id"),
            literal("delivery").label("kind"),
            n.source_refs["version"].as_integer().label("version"),
            n.source_refs["digest"].as_string().label("digest"),
            *owner,
            n.first_received_at.label("occurred_at"),
            t.outcome.label("summary"),
            literal(0).label("priority"),
        )
    )
    if workspace_id:
        reports, deliveries = (
            reports.where(w.workspace_id == workspace_id),
            deliveries.where(w.workspace_id == workspace_id),
        )
    if task_ids is not None:
        reports, deliveries = (
            reports.where(w.id.in_(task_ids)),
            deliveries.where(w.id.in_(task_ids)),
        )
    if query:
        # Narrow the candidate tasks before resolving the source. Check the newest result again
        # after ranking so an obsolete report cannot keep a workspace in search results.
        possible = union_all(
            select(p.work_item_id).where(
                p.kind == "result",
                p.created_at >= since,
                p.summary.contains(query, autoescape=True),
            ),
            select(t.work_item_id).where(t.outcome.contains(query, autoescape=True)),
        ).subquery()
        candidate = w.id.in_(select(possible.c.work_item_id))
        reports, deliveries = reports.where(candidate), deliveries.where(candidate)
    evidence = union_all(reports, deliveries).subquery()
    rank = func.row_number().over(
        partition_by=evidence.c.task_id,
        order_by=(evidence.c.priority.desc(), evidence.c.occurred_at.desc(), evidence.c.id.desc()),
    )
    ranked = select(evidence, rank.label("rank")).subquery()
    stmt = select(*(ranked.c[key] for key in HyperWorkspaceActivity.model_fields)).where(
        ranked.c.rank == 1
    )
    return stmt.where(ranked.c.summary.contains(query, autoescape=True)) if query else stmt


async def activity_page(
    conn: AsyncConnection, workspace_id: str, limit: int, cursor: str | None, task_id: str | None
) -> HyperWorkspaceActivityPage:
    if not await conn.scalar(
        select(workspaces.c.id).where(
            workspaces.c.id == workspace_id,
            workspaces.c.deleted_at.is_(None),
            workspaces.c.archived_at.is_(None),
        )
    ):
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Active workspace not found.", 404)
    key = canonical_json([workspace_id, task_id]) if task_id else workspace_id
    scope = await DirectoryCursor.for_query(conn, "workspace_activity", key)
    activity = recent_activity(workspace_id, task_ids=[task_id] if task_id else None).subquery()
    statement = select(activity)
    if cursor:
        stamp, task = scope.after(cursor).split("|", 1)
        statement = statement.where(
            tuple_(activity.c.occurred_at, activity.c.task_id) < (stamp, task)
        )
    rows = (
        (
            await conn.execute(
                statement.order_by(activity.c.occurred_at.desc(), activity.c.task_id.desc()).limit(
                    limit + 1
                )
            )
        )
        .mappings()
        .all()
    )
    return HyperWorkspaceActivityPage(
        items=[HyperWorkspaceActivity.model_validate(row) for row in rows[:limit]],
        next_cursor=scope.encode(rows[limit - 1].occurred_at + "|" + rows[limit - 1].task_id)
        if len(rows) > limit
        else None,
    )
