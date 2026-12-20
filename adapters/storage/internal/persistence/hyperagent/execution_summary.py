"""Publish the ordinary work order's execution results independently of acceptance."""

from collections.abc import Iterable
from typing import Literal

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.development_tables import developments
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_activity import (
    with_execution,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import (
    reply_receipt,
    verification_checks,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import signal
from zeekagent.adapters.storage.internal.persistence.hyperagent.report_sources import (
    registered_location,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    notifications,
    objectives,
    plan_edges,
    plan_outcomes,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction, database_epoch
from zeekagent.domain.hyper_notifications import HyperExecutionResult, VerificationIssue
from zeekagent.domain.hyper_tasks import HyperCheckSummary
from zeekagent.domain.runs import TERMINAL_STATUSES
from zeekagent.domain.serialization import content_digest, utc_now

EXECUTION_SUMMARY = "execution_summary"


def verification_issue(checks: list[HyperCheckSummary]) -> VerificationIssue | None:
    """Describe only the service check state of an incomplete, confirmed reply."""
    states = {check.status for check in checks if check.required}
    if "failed" in states:
        return "failed"
    if "stale" in states:
        return "stale"
    if "blocked" in states or "missing" in states:
        return "blocked"
    return None


async def publish_execution_summary(tx: Transaction, goal: str) -> None:
    conn = tx.connection
    g, i, t, w, r = objectives.c, inputs.c, target_resolutions.c, work_items.c, runs.c
    epoch = await database_epoch(conn)
    pending = (
        select(transitions.c.id)
        .where(
            transitions.c.objective_id == g.id,
            transitions.c.input_revision == g.input_revision,
            transitions.c.database_epoch == epoch,
            transitions.c.status.in_(("pending", "leased", "held")),
        )
        .correlate(objectives)
        .exists()
    )
    targets = (
        objectives.join(inputs, and_(i.objective_id == g.id, i.input_revision == g.input_revision))
        .join(
            target_resolutions, and_(t.objective_id == g.id, t.input_revision == g.input_revision)
        )
        .outerjoin(work_items, and_(w.id == t.work_item_id, w.input_revision == g.input_revision))
        .outerjoin(workspaces, workspaces.c.id == w.workspace_id)
    )
    rows = (
        (
            await conn.execute(
                select(
                    g.input_revision,
                    g.closure,
                    w.id.label("task_id"),
                    w.workspace_id,
                    w.session_id,
                    w.intent,
                    w.management_state,
                    workspaces.c.display_name.label("workspace_name"),
                    sessions.c.id.label("linked_session"),
                    r.id,
                    r.turn_id,
                    r.generation,
                    r.status,
                    func.coalesce(unsettled_work, False).label("unsettled"),
                    and_(
                        registered_location(),
                        workspaces.c.archived_at.is_(None),
                        workspaces.c.deleted_at.is_(None),
                        sessions.c.archived_at.is_(None),
                    ).label("location_matches"),
                    (
                        stale_execution_input()
                        | unmet_prerequisite(plan_outcomes, plan_edges, work_items)
                    ).label("invalid_dependencies"),
                    func.coalesce(
                        select(
                            developments.c.snapshot_json["verification_policy"][
                                "strategy"
                            ].as_string()
                        )
                        .where(developments.c.id == w.development_id)
                        .correlate(work_items)
                        .scalar_subquery(),
                        w.execution_settings["verification_strategy"].as_string(),
                        "standard",
                    ).label("strategy"),
                )
                .select_from(with_execution(targets))
                .where(
                    g.id == goal,
                    g.intent == "active",
                    ~g.review_required,
                    i.issuer_kind == "user",
                    i.delivery_state == "proposed",
                    func.coalesce(
                        i.execution_settings["verification_strategy"].as_string(), "standard"
                    )
                    != "goal",
                    ~pending,
                )
                .order_by(t.proposal_index)
            )
        )
        .mappings()
        .all()
    )
    if not rows or any(
        not row.location_matches
        or row.unsettled
        or row.invalid_dependencies
        or row.strategy == "goal"
        or row.intent == "paused"
        or (
            row.status not in TERMINAL_STATUSES
            and (
                row.session_id is not None
                or (row.intent != "stopped" and row.closure != "completed")
            )
        )
        for row in rows
    ):
        return
    rows = list({row.task_id: row for row in rows}.values())
    revision = rows[0].input_revision
    signature = content_digest(
        [
            epoch,
            goal,
            revision,
            [
                [row.task_id, row.id, row.generation, row.status, row.intent, row.management_state]
                for row in rows
            ],
        ]
    )
    n = notifications.c
    if await conn.scalar(
        select(n.id).where(
            n.objective_id == goal, n.purpose == EXECUTION_SUMMARY, n.batch_key == signature
        )
    ):
        return

    results = []
    for row in rows:
        status: Literal["completed", "failed", "incomplete"] = "incomplete"
        verification = None
        issue = None
        if row.intent != "stopped" and row.management_state == "managed":
            if row.status == "failed":
                status = "failed"
            elif row.status == "succeeded":
                reply, _ = await reply_receipt(conn, row)
                if reply is not None and not reply.user_ended:
                    status = "completed"
                    verification = reply.verification_status
                    if verification == "incomplete" and row.linked_session:
                        _, checks = await verification_checks(conn, row.id, row.workspace_id)
                        issue = verification_issue(checks)
        results.append(
            HyperExecutionResult(
                task_id=row.task_id,
                workspace_id=row.workspace_id,
                workspace_name=row.workspace_name,
                session_id=row.linked_session,
                status=status,
                verification_status=verification,
                verification_issue=issue,
            ).model_dump(mode="json")
        )

    now = utc_now().isoformat()
    published = await conn.scalar(
        insert(notifications)
        .values(
            id="hnotice_" + signature[7:39],
            objective_id=goal,
            purpose=EXECUTION_SUMMARY,
            subject_kind="objective",
            subject_id=goal,
            priority=0,
            source_refs={"count": len(results), "results": results},
            batch_key=signature,
            first_received_at=now,
            due_at=now,
            max_due_at=now,
            semantic_revision=revision,
            read_revision=revision,
            status="published",
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing()
        .returning(n.id)
    )
    if published:
        await signal(tx, "hyper.notification.published", goal, published, revision)


async def available_sessions(
    conn: AsyncConnection, results: Iterable[HyperExecutionResult]
) -> set[tuple[str, str]]:
    candidates = {result.session_id for result in results if result.session_id}
    if not candidates:
        return set()
    s, w = sessions.c, workspaces.c
    rows = await conn.execute(
        select(s.workspace_id, s.id)
        .join(workspaces, w.id == s.workspace_id)
        .where(
            s.id.in_(candidates),
            s.archived_at.is_(None),
            s.deleted_at.is_(None),
            w.archived_at.is_(None),
            w.deleted_at.is_(None),
        )
    )
    return {(workspace, session) for workspace, session in rows}
