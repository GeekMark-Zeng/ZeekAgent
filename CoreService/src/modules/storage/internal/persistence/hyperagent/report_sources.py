"""Resolve reports through their original work item, session and execution generation."""

from functools import cache
from typing import Any

from sqlalchemy import Select, and_, bindparam, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_inquiries import (
    PROGRESS_EXCERPT_LENGTH,
    HyperLatestProgressReport,
    HyperProgressReportPreview,
    HyperWorkspaceReport,
    HyperWorkspaceReportPage,
)
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.purpose_tables import purpose_claims
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_task_plan,
    task_requires_review,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    mandates,
    objectives,
    plan_edges,
    plan_outcomes,
    target_resolutions,
    work_items,
    workspace_reports,
)
from zeekagent.modules.storage.internal.persistence.run_tables import runs


def workspace_owners() -> Select[tuple[Any, ...]]:
    w, a, r, g, s, ws = work_items.c, assignments.c, runs.c, objectives.c, sessions.c, workspaces.c
    limit = r.snapshot_json["execution_limit"]
    return (
        select(
            g.id.label("objective_id"),
            w.id.label("task_id"),
            w.workspace_id,
            w.session_id,
            ws.display_name.label("workspace_name"),
            r.id.label("run_id"),
            r.generation,
        )
        .select_from(
            work_items.join(objectives, g.id == w.objective_id)
            .join(assignments, a.work_item_id == w.id)
            .join(
                runs,
                (r.id == a.run_id)
                & (r.generation == a.generation)
                & (r.session_id == w.session_id),
            )
            .join(sessions, (s.id == w.session_id) & (s.workspace_id == w.workspace_id))
            .join(workspaces, ws.id == w.workspace_id)
        )
        .where(
            w.management_state == "managed",
            ~task_requires_review(),
            s.archived_at.is_(None),
            s.deleted_at.is_(None),
            ws.archived_at.is_(None),
            ws.deleted_at.is_(None),
            w.development_id == r.snapshot_json["development_id"].as_string(),
            w.id == limit["work_item_id"].as_string(),
            a.run_limit_ref == r.snapshot_json["execution_limit_ref"].as_string(),
        )
    )


def report_rows() -> Select[tuple[Any, ...]]:
    p = workspace_reports.c
    return (
        workspace_owners()
        .join(
            workspace_reports,
            (p.work_item_id == work_items.c.id)
            & (p.objective_id == objectives.c.id)
            & (p.run_id == runs.c.id)
            & (p.generation == runs.c.generation),
        )
        .add_columns(
            p.id,
            p.version,
            p.content_digest.label("digest"),
            p.kind,
            p.summary,
            p.created_at,
            p.review_id,
        )
    )


def live_owner() -> Select[tuple[Any, ...]]:
    r, w, g, a, m = runs.c, work_items.c, objectives.c, assignments.c, mandates.c
    return (
        workspace_owners()
        .join(
            mandates,
            (m.id == r.snapshot_json["execution_limit"]["mandate_id"].as_string())
            & (m.objective_id == g.id),
        )
        .where(
            a.status == "active",
            m.status == "active",
            m.version == a.mandate_revision,
            g.intent != "stopped",
            w.intent != "stopped",
            current_task_plan(),
        )
    )


def registered_location() -> ColumnElement[bool]:
    t, w = target_resolutions.c, work_items.c
    return and_(
        t.work_item_id == w.id,
        t.objective_id == w.objective_id,
        t.input_revision == w.input_revision,
        t.workspace["id"].as_string() == w.workspace_id,
        func.coalesce(t.workspace["location_epoch"].as_integer(), 1) == workspaces.c.location_epoch,
    )


def newer_report_exists() -> ColumnElement[bool]:
    p, newer = workspace_reports.c, workspace_reports.alias("later_report").c
    return (
        select(newer.id)
        .where(
            newer.work_item_id == p.work_item_id,
            newer.run_id == p.run_id,
            newer.generation == p.generation,
            newer.kind == p.kind,
            tuple_(newer.created_at, newer.id) > tuple_(p.created_at, p.id),
        )
        .correlate(workspace_reports)
        .exists()
    )


def current_report_sources() -> Select[tuple[Any, ...]]:
    p, w, r = workspace_reports.c, work_items.c, runs.c
    return (
        live_owner()
        .join(target_resolutions, registered_location())
        .join(
            workspace_reports,
            and_(
                p.work_item_id == w.id,
                p.objective_id == w.objective_id,
                p.run_id == r.id,
                p.generation == r.generation,
            ),
        )
        .where(~stale_execution_input(), ~unmet_prerequisite(plan_outcomes, plan_edges, work_items))
    )


async def task_reports(
    conn: AsyncConnection,
    task: str,
    limit: int,
    cursor: str | None,
    objective_id: str | None,
    report_id: str | None,
) -> HyperWorkspaceReportPage:
    owner = await conn.scalar(select(work_items.c.objective_id).where(work_items.c.id == task))
    if owner is None or objective_id is not None and owner != objective_id:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination work item not found.", 404)
    scope = await DirectoryCursor.for_query(
        conn, "workspace_reports", canonical_json([task, owner, report_id])
    )
    p = workspace_reports.c
    q = (
        report_rows()
        .outerjoin(purpose_claims, purpose_claims.c.report_id == p.id)
        .add_columns(purpose_claims.c.description.label("workspace_purpose"))
        .where(p.work_item_id == task)
    )
    if report_id is not None:
        q = q.where(p.id == report_id)
    if cursor:
        stamp, identity = scope.after(cursor).split("|", 1)
        q = q.where(tuple_(p.created_at, p.id) < (stamp, identity))
    rows = (
        (await conn.execute(q.order_by(p.created_at.desc(), p.id.desc()).limit(limit + 1)))
        .mappings()
        .all()
    )
    return HyperWorkspaceReportPage(
        items=[
            HyperWorkspaceReport.model_validate(
                {k: r[k] for k in HyperWorkspaceReport.model_fields}
            )
            for r in rows[:limit]
        ],
        next_cursor=scope.encode(rows[limit - 1].created_at + "|" + rows[limit - 1].id)
        if len(rows) > limit
        else None,
    )


@cache
def latest_progress_query() -> Select[tuple[Any, ...]]:
    """Reuse the query shape. Ownership, permissions and the actual report are read every time."""
    p = workspace_reports.c
    return (
        current_report_sources()
        .add_columns(
            p.id,
            p.kind,
            p.version,
            p.content_digest.label("digest"),
            func.substr(p.summary, 1, PROGRESS_EXCERPT_LENGTH + 1).label("excerpt"),
            p.created_at,
        )
        .where(
            p.objective_id == bindparam("progress_objective"),
            p.kind == "progress",
            objectives.c.closure == "open",
            runs.c.status.in_(("running", "waiting_approval", "waiting_input", "paused")),
        )
        .order_by(p.created_at.desc(), p.id.desc())
        .limit(1)
    )


async def latest_progress_report(
    conn: AsyncConnection, objective: str
) -> HyperLatestProgressReport:
    if not await conn.scalar(select(objectives.c.id).where(objectives.c.id == objective)):
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination objective not found.", 404)
    row = (
        (await conn.execute(latest_progress_query(), {"progress_objective": objective}))
        .mappings()
        .one_or_none()
    )
    preview = None
    if row:
        fields = {key: row[key] for key in HyperProgressReportPreview.model_fields}
        excerpt = str(fields["excerpt"])
        if len(excerpt) > PROGRESS_EXCERPT_LENGTH:
            fields["excerpt"] = excerpt[: PROGRESS_EXCERPT_LENGTH - 1].rstrip() + "\u2026"
        preview = HyperProgressReportPreview.model_validate(fields)
    return HyperLatestProgressReport(objective_id=objective, report=preview)
