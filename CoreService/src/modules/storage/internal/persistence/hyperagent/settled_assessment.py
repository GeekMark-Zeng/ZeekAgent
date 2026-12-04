"""Recognize a settled, unsuccessful acceptance round without publishing a successful delivery."""

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.serialization import content_digest
from zeekagent.modules.storage.internal.persistence.hyperagent.execution_report import reply_receipt
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.optional_sources import (
    has_optional,
    required_targets,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.report_sources import (
    current_report_sources,
    live_owner,
    newer_report_exists,
    registered_location,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    plan_edges,
    plan_outcomes,
    target_resolutions,
    transitions,
    work_items,
    workspace_reports,
)
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import database_epoch


async def settled_assessment_digest(conn: AsyncConnection, goal: str) -> str | None:
    g, t, w, r = objectives.c, target_resolutions.c, work_items.c, runs.c
    epoch = await database_epoch(conn)
    pending = (
        select(transitions.c.id)
        .where(
            transitions.c.objective_id == g.id,
            transitions.c.database_epoch == epoch,
            transitions.c.input_revision == g.input_revision,
            transitions.c.status.in_(("pending", "leased", "held")),
        )
        .correlate(objectives)
        .exists()
    )
    targets = (
        await conn.execute(
            select(
                t.work_item_id,
                t.proposal_index,
                g.input_revision,
                g.requirements_revision,
                g.control_epoch,
            )
            .join_from(
                objectives,
                target_resolutions,
                (t.objective_id == g.id) & (t.input_revision == g.input_revision),
            )
            .join(
                inputs,
                (inputs.c.objective_id == g.id) & (inputs.c.input_revision == g.input_revision),
            )
            .where(
                g.id == goal,
                g.closure == "open",
                g.intent == "active",
                ~g.review_required,
                inputs.c.issuer_kind == "user",
                inputs.c.delivery_state == "proposed",
                ~pending,
            )
            .order_by(t.proposal_index)
        )
    ).all()
    if not targets or any(not target.work_item_id for target in targets):
        return None
    expected = {target.work_item_id for target in targets}
    # Waiting decisions, in-flight effects, restored scopes and removed recipients cannot issue
    # a negative final assessment. Match the whole current plan before looking at any verdict.
    settled = (
        (
            await conn.execute(
                live_owner()
                .join(target_resolutions, registered_location())
                .with_only_columns(
                    w.id.label("task"),
                    w.workspace_id,
                    t.workspace,
                    r.id,
                    r.version,
                    r.session_id,
                    r.turn_id,
                    r.generation,
                    r.status,
                )
                .where(
                    g.id == goal,
                    w.intent == "active",
                    r.status.in_(("succeeded", "failed", "cancelled")),
                    ~unsettled_work,
                    ~stale_execution_input(),
                    ~unmet_prerequisite(plan_outcomes, plan_edges, work_items),
                )
                .order_by(w.id)
            )
        )
        .mappings()
        .all()
    )
    if len(settled) != len(expected) or {run.task for run in settled} != expected:
        return None
    revision = targets[0].input_revision
    required = expected
    if await conn.scalar(select(has_optional(goal))):
        indices = set(await conn.scalars(select(required_targets(goal, revision).c.proposal_index)))
        required = {t.work_item_id for t in targets if t.proposal_index in indices}
    has_gap = False
    facts: list[JsonValue] = []
    for run in settled:
        reply, _ = await reply_receipt(conn, run)
        if run.task in required and (
            not reply or reply.verification_status != "completed" or reply.user_ended
        ):
            has_gap = True
        facts.append(
            [
                run.task,
                run.workspace_id,
                run.workspace,
                run.session_id,
                run.id,
                run.generation,
                run.status,
                run.version,
                reply.model_dump(mode="json") if reply else None,
            ]
        )
    if not has_gap:
        return None
    p = workspace_reports.c
    refs = await conn.execute(
        current_report_sources()
        .with_only_columns(p.work_item_id, p.id, p.version, p.content_digest)
        .where(p.objective_id == goal, p.kind == "result", ~newer_report_exists())
        .order_by(p.work_item_id, p.id)
    )
    return content_digest(
        [
            epoch,
            goal,
            revision,
            targets[0].requirements_revision,
            targets[0].control_epoch,
            facts,
            [list(row) for row in refs],
        ]
    )
