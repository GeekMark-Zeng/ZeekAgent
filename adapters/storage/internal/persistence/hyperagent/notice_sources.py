"""Resolve notification links in a read snapshot against their original owners and revisions."""

from datetime import datetime
from typing import Any

from sqlalchemy import and_, case, func, literal, select, union_all
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, CompoundSelect, Select

from zeekagent.adapters.storage.internal.persistence.approval_repository import due_reviews
from zeekagent.adapters.storage.internal.persistence.approval_tables import approvals
from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
    session_messages,
    sessions,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.copy_blockers import FAILED_COPY
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.report_sources import (
    registered_location,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_task_plan,
    task_requires_review,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    mandates,
    notifications,
    objectives,
    plan_edges,
    plan_outcomes,
    target_resolutions,
    work_items,
    workspace_reports,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import run_questions, runs
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.hyper_notifications import (
    HyperNotificationMember,
    HyperNotificationSource,
    NoticeState,
)
from zeekagent.domain.runs import TERMINAL_STATUSES
from zeekagent.domain.serialization import utc_now


def bound_sources() -> Select[tuple[Any, ...]]:
    n, w, a, r, g = notifications.c, work_items.c, assignments.c, runs.c, objectives.c
    return (
        select(
            n.id.label("notice"),
            n.subject_id,
            n.semantic_revision,
            n.purpose,
            w.id.label("task_id"),
            w.workspace_id,
            workspaces.c.display_name.label("workspace_name"),
            w.session_id,
            r.id.label("run_id"),
            a.generation,
            g.intent.label("goal_intent"),
            w.intent.label("item_intent"),
            r.status.label("run_state"),
            r.version.label("run_version"),
            a.status.label("binding"),
        )
        .select_from(
            notifications.join(
                work_items,
                (w.id == n.source_refs["task_id"].as_string()) & (w.objective_id == n.objective_id),
            )
            .join(objectives, g.id == w.objective_id)
            .join(
                assignments,
                (a.work_item_id == w.id)
                & (a.run_id == n.source_refs["run_id"].as_string())
                & (a.generation == n.source_refs["generation"].as_integer()),
            )
            .join(
                runs,
                (r.id == a.run_id)
                & (r.session_id == w.session_id)
                & (r.generation == a.generation),
            )
            .join(
                sessions,
                (sessions.c.id == w.session_id) & (sessions.c.workspace_id == w.workspace_id),
            )
            .join(workspaces, workspaces.c.id == w.workspace_id)
        )
        .where(
            ~task_requires_review(),
            w.management_state == "managed",
            workspaces.c.deleted_at.is_(None),
            workspaces.c.archived_at.is_(None),
            sessions.c.deleted_at.is_(None),
            sessions.c.archived_at.is_(None),
            r.snapshot_json["development_id"].as_string() == w.development_id,
            r.snapshot_json["execution_limit_ref"].as_string() == a.run_limit_ref,
            r.snapshot_json["execution_limit"]["work_item_id"].as_string() == w.id,
        )
    )


_bound = bound_sources()


def stage_sources(*, current: bool, allow_paused: bool = False) -> Select[tuple[Any, ...]]:
    n, m, v, w, g, r = (
        notifications.c,
        messages.c,
        message_versions.c,
        work_items.c,
        objectives.c,
        runs.c,
    )
    digest = v.snapshot_json["content_digest"].as_string()
    blocks = func.json_each(v.snapshot_json, "$.content_blocks").table_valued("key", "value")
    excerpt = (
        select(func.substr(func.json_extract(blocks.c.value, "$.text"), 1, 160))
        .where(func.json_extract(blocks.c.value, "$.type") == "text")
        .order_by(blocks.c.key)
        .limit(1)
        .correlate(message_versions)
        .scalar_subquery()
    )
    query = _bound.join(
        messages,
        (m.id == n.subject_id)
        & (m.owner_session_id == w.session_id)
        & (m.turn_id == r.turn_id)
        & (m.role == "assistant"),
    )
    attached = session_messages.c
    query = (
        query.join(
            session_messages, (attached.session_id == w.session_id) & (attached.message_id == m.id)
        )
        .join(
            message_versions,
            (v.message_id == m.id)
            & (v.version == n.source_refs["version"].as_integer())
            & (digest == n.source_refs["digest"].as_string()),
        )
        .where(attached.frozen_version.is_(None) | (attached.frozen_version == v.version))
        .add_columns(
            v.version.label("source_version"),
            digest.label("digest"),
            excerpt.label("label"),
            literal(False).label("pending"),
        )
    )
    if current:
        limit = r.snapshot_json["execution_limit"]
        query = (
            query.join(target_resolutions, registered_location())
            .join(
                mandates,
                (mandates.c.id == limit["mandate_id"].as_string())
                & (mandates.c.objective_id == g.id),
            )
            .where(
                assignments.c.status == "active",
                r.status == "succeeded",
                w.intent != "stopped" if allow_paused else w.intent == "active",
                g.intent != "stopped" if allow_paused else g.intent == "active",
                current_task_plan(),
                w.input_revision == n.source_refs["plan_revision"].as_integer(),
                m.status == "completed",
                m.version == v.version,
                m.content_digest == digest,
                ~unsettled_work,
                mandates.c.status == "active",
                mandates.c.version == limit["mandate_revision"].as_integer(),
                ~stale_execution_input(),
                ~unmet_prerequisite(plan_outcomes, plan_edges, work_items),
            )
        )
    return query


def actionable_choice() -> ColumnElement[bool]:
    g, t = objectives.c, target_resolutions.c
    return and_(
        ~g.review_required,
        t.input_revision == g.input_revision,
        t.state != "registered",
        g.intent == "active",
    )


def unread_notification() -> ColumnElement[bool]:
    """A completed selection stays in history without inviting another response."""
    n, t, g = notifications.c, target_resolutions.c, objectives.c
    needs_choice = (
        select(t.id)
        .join(objectives, g.id == t.objective_id)
        .where(t.id == n.subject_id, t.objective_id == n.objective_id, actionable_choice())
        .correlate(notifications)
        .exists()
    )
    return and_(
        n.status == "published",
        n.read_revision < n.semantic_revision,
        (n.purpose != "workspace_choice") | needs_choice,
    )


def choice_sources() -> Select[tuple[Any, ...]]:
    n, g, t = notifications.c, objectives.c, target_resolutions.c
    return (
        select(
            n.id,
            t.id.label("target"),
            t.version,
            t.outcome,
            t.state,
            t.workspace,
            actionable_choice().label("actionable"),
        )
        .select_from(
            notifications.join(objectives, g.id == n.objective_id).join(
                target_resolutions, (t.objective_id == g.id) & (t.id == n.subject_id)
            )
        )
        .where(~g.review_required, n.purpose == "workspace_choice")
    )


def bound_notice(kind: str, now: datetime) -> Select[tuple[Any, ...]]:
    n, g, a, q = notifications.c, objectives.c, approvals.c, run_questions.c
    query = _bound
    if kind == "question":
        query = query.join(
            run_questions,
            (q.id == n.subject_id) & (q.run_id == runs.c.id) & (q.generation == runs.c.generation),
        ).add_columns(
            q.version.label("source_version"),
            func.substr(q.prompt, 1, 160).label("label"),
            (q.status == "pending").label("pending"),
        )
    elif kind == "approval":
        query = query.join(
            approvals,
            (a.id == n.subject_id)
            & (a.run_id == runs.c.id)
            & (a.snapshot_json["generation"].as_integer() == runs.c.generation),
        ).add_columns(
            a.version.label("source_version"),
            a.snapshot_json["normalized_action"]["tool"].as_string().label("label"),
            and_(
                a.status == "pending",
                a.request_version == n.semantic_revision,
                ~due_reviews(now),
            ).label("pending"),
        )
    elif kind == "milestone":
        query = query.add_columns(
            n.semantic_revision.label("source_version"),
            n.source_refs["milestone"].as_string().label("milestone"),
            n.source_refs["count"].as_integer().label("count"),
            literal(None).label("label"),
        )
    elif kind == "workspace_report":
        p = workspace_reports.c
        query = query.join(
            workspace_reports,
            (p.id == n.subject_id)
            & (p.work_item_id == work_items.c.id)
            & (p.objective_id == g.id)
            & (p.run_id == runs.c.id)
            & (p.generation == runs.c.generation)
            & (p.version == n.semantic_revision),
        ).add_columns(
            p.version.label("source_version"),
            p.content_digest.label("digest"),
            func.substr(p.summary, 1, 1200).label("label"),
            p.kind.label("report_kind"),
            literal(False).label("pending"),
        )
    elif kind == "blocked":
        c = working_copies.c
        copy_subject = n.source_refs["copy_id"].as_string()
        diagnostics = func.json_each(c.snapshot_json, "$.diagnostics").table_valued("value")
        diagnostic = (
            select(func.json_extract(diagnostics.c.value, "$.message"))
            .where(func.json_extract(diagnostics.c.value, "$.severity") == "error")
            .limit(1)
            .correlate(working_copies)
            .scalar_subquery()
        )
        query = (
            query.outerjoin(
                working_copies,
                (c.id == copy_subject)
                & (c.id == n.subject_id)
                & (c.id == sessions.c.working_copy_id)
                & (c.session_id == work_items.c.session_id),
            )
            .where(copy_subject.is_(None) | c.id.is_not(None))
            .add_columns(
                c.id.label("copy_id"),
                func.coalesce(c.version, runs.c.version).label("source_version"),
                func.substr(
                    case(
                        (c.id.is_not(None), diagnostic),
                        else_=runs.c.snapshot_json["reason"].as_string(),
                    ),
                    1,
                    160,
                ).label("label"),
                case(
                    (
                        c.id.is_not(None),
                        and_(runs.c.status == "queued", c.status.in_(FAILED_COPY)),
                    ),
                    else_=runs.c.status.in_(("failed", "recovery_required")),
                ).label("pending"),
            )
        )
    else:
        query = stage_sources(current=False)
    if kind in {"question", "approval", "blocked"}:
        available = and_(
            assignments.c.status == "active",
            g.intent != "stopped",
            work_items.c.intent != "stopped",
        )
        if kind in {"question", "approval"}:
            available = and_(available, runs.c.status.not_in(TERMINAL_STATUSES))
        query = query.add_columns(
            and_(available, query.selected_columns.pending).label("actionable")
        )
    return query.where(n.purpose == kind)


def pending_subjects(now: datetime, objective: str | None) -> CompoundSelect[tuple[Any, ...]]:
    n = notifications.c
    candidates = [
        choice_sources(),
        *(bound_notice(kind, now) for kind in ("question", "approval", "blocked")),
    ]
    filters = [n.status == "published"]
    if objective is not None:
        filters.append(n.objective_id == objective)
    return union_all(
        *(
            query.with_only_columns(n.id)
            .where(query.selected_columns.actionable, *filters)
            .correlate(None)
            for query in candidates
        )
    )


async def resolve_sources(
    conn: AsyncConnection,
    identifiers: dict[str, list[str]],
    *,
    now: datetime | None = None,
) -> dict[str, HyperNotificationMember]:
    result: dict[str, HyperNotificationMember] = {}
    n = notifications.c
    now = now or utc_now()
    choices = identifiers.get("workspace_choice")
    if choices:
        rows = await conn.execute(choice_sources().where(n.id.in_(choices)))
        for row in rows:
            pending = row.actionable
            state: NoticeState = (
                "resolved" if row.state == "registered" else "pending" if pending else "unavailable"
            )
            result[row.id] = HyperNotificationMember(
                id=row.id,
                state=state,
                source=HyperNotificationSource(
                    kind="target",
                    id=row.target,
                    version=row.version,
                    label=row.outcome,
                    workspace_id=row.workspace["id"] if row.workspace else None,
                    workspace_name=row.workspace["name"] if row.workspace else None,
                )
                if pending
                else None,
            )
    for kind in (
        "question",
        "approval",
        "blocked",
        "stage_result",
        "workspace_report",
        "milestone",
    ):
        ids = identifiers.get(kind)
        if not ids:
            continue
        query = bound_notice(kind, now).where(n.id.in_(ids))
        for row in (await conn.execute(query)).mappings():
            delivered = kind in {"stage_result", "workspace_report", "milestone"}
            state = "resolved"
            if delivered:
                state = "recorded"
            elif row.pending:
                state = "pending" if row.actionable else "unavailable"
            source = None
            if state in {"pending", "recorded"}:
                source = HyperNotificationSource.model_validate(
                    {
                        **{
                            key: row[key]
                            for key in (
                                "task_id",
                                "workspace_id",
                                "workspace_name",
                                "session_id",
                                "run_id",
                                "generation",
                                "label",
                            )
                        },
                        "id": row.run_id if kind == "milestone" else row.subject_id,
                        "kind": "working_copy"
                        if row.get("copy_id")
                        else {"blocked": "run", "stage_result": "message", "milestone": "run"}.get(
                            kind, kind
                        ),
                        "milestone": row.get("milestone"),
                        "count": row.get("count"),
                        "version": row.source_version,
                        "digest": row.get("digest"),
                        "report_kind": row.get("report_kind"),
                    }
                )
            result[row.notice] = HyperNotificationMember(
                id=row.notice,
                source=source,
                state=state,
            )
    return result
