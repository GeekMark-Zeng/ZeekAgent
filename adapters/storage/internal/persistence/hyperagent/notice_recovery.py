"""Recover currently actionable subjects from databases predating the notification feed."""

from typing import Any

from sqlalchemy import literal, select, union_all
from sqlalchemy.sql.selectable import CompoundSelect

from zeekagent.adapters.storage.internal.persistence.approval_repository import due_reviews
from zeekagent.adapters.storage.internal.persistence.approval_tables import approvals
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.copy_blockers import (
    FAILED_COPY,
    bound_copies,
    sync_copy_blocker,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import publish_subject
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    task_requires_review,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    notifications,
    objectives,
    target_resolutions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import run_questions, runs
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.runs import TERMINAL_STATUSES
from zeekagent.domain.serialization import utc_now


def missing_subjects() -> CompoundSelect[tuple[Any, ...]]:
    n, g, w, a, r = notifications.c, objectives.c, work_items.c, assignments.c, runs.c
    choices = target_resolutions.c
    pending = []
    for kind, table, revision, generation in (
        (
            "approval",
            approvals,
            approvals.c.request_version,
            approvals.c.snapshot_json["generation"].as_integer(),
        ),
        ("question", run_questions, run_questions.c.version, run_questions.c.generation),
    ):
        c = table.c
        task = r.snapshot_json["execution_limit"]["work_item_id"].as_string()
        # Start with the partial index of pending subjects, even on an old database.
        owner = (
            select(g.id)
            .select_from(
                assignments.join(work_items, w.id == a.work_item_id)
                .join(objectives, g.id == w.objective_id)
                .join(
                    sessions,
                    (sessions.c.id == r.session_id) & (sessions.c.workspace_id == w.workspace_id),
                )
                .join(workspaces, workspaces.c.id == w.workspace_id)
            )
            .where(
                a.run_id == r.id,
                a.generation == r.generation,
                a.status == "active",
                w.management_state == "managed",
                w.intent != "stopped",
                g.intent != "stopped",
                ~task_requires_review(),
                w.session_id == r.session_id,
                sessions.c.deleted_at.is_(None),
                sessions.c.archived_at.is_(None),
                workspaces.c.deleted_at.is_(None),
                workspaces.c.archived_at.is_(None),
                a.run_limit_ref == r.snapshot_json["execution_limit_ref"].as_string(),
                w.development_id == r.snapshot_json["development_id"].as_string(),
                w.id == task,
                ~select(n.id)
                .where(
                    n.objective_id == g.id,
                    n.purpose == kind,
                    n.subject_kind == kind,
                    n.subject_id == c.id,
                    n.semantic_revision >= revision,
                    n.source_refs["generation"].as_integer() == r.generation,
                )
                .correlate(table, objectives, runs)
                .exists(),
            )
            .correlate(table, runs)
        )
        goal = select(w.objective_id).where(w.id == task).correlate(runs).scalar_subquery()
        query = (
            select(
                literal(kind).label("kind"),
                c.id.label("subject"),
                revision.label("revision"),
                goal.label("goal"),
                task.label("task"),
                r.id.label("run"),
                r.generation,
            )
            .select_from(table.join(runs, (r.id == c.run_id) & (r.generation == generation)))
            .where(c.status == "pending", r.status.not_in(TERMINAL_STATUSES), owner.exists())
        )
        if kind == "approval":
            query = query.where(~due_reviews(utc_now()))
        pending.append(query)
    target = (
        select(
            literal("workspace_choice"),
            choices.id,
            choices.version,
            g.id,
            literal(None),
            literal(None),
            literal(None),
        )
        .select_from(target_resolutions.join(objectives, g.id == choices.objective_id))
        .where(
            choices.state != "registered",
            choices.input_revision == g.input_revision,
            g.intent == "active",
            ~g.review_required,
            ~select(n.id)
            .where(
                n.objective_id == g.id,
                n.purpose == "workspace_choice",
                n.subject_kind == "workspace_choice",
                n.subject_id == choices.id,
            )
            .exists(),
        )
    )
    copies = bound_copies().where(working_copies.c.status.in_(FAILED_COPY)).subquery()
    failed = select(
        literal("blocked"),
        copies.c.subject,
        copies.c.revision,
        copies.c.goal,
        copies.c.task,
        copies.c.run,
        copies.c.generation,
    ).where(
        ~select(n.id)
        .where(
            n.objective_id == copies.c.goal,
            n.subject_kind == "blocked",
            n.purpose == "blocked",
            n.subject_id == copies.c.subject,
            n.semantic_revision >= copies.c.revision,
            n.source_refs["run_id"].as_string() == copies.c.run,
        )
        .exists()
    )
    return union_all(*pending, target, failed).limit(32)


async def recover_notice_page(database: Database) -> bool:
    statement = missing_subjects()
    async with database.engine.connect() as conn:
        if not (await conn.execute(statement.limit(1))).first():
            return False
    async with database.transaction() as tx:
        rows = (await tx.connection.execute(statement)).all()
        for row in rows:
            if row.kind == "blocked":
                session = await tx.connection.scalar(
                    select(working_copies.c.session_id).where(working_copies.c.id == row.subject)
                )
                if session:
                    await sync_copy_blocker(tx, session, failed_only=True)
                continue
            await publish_subject(
                tx,
                row.goal,
                row.kind,
                row.subject,
                row.revision,
                {"task_id": row.task, "run_id": row.run, "generation": row.generation}
                if row.task
                else {},
                utc_now(),
            )
    return len(rows) == 32
