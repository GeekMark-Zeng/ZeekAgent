"""Recognize a settled, unsuccessful acceptance round without publishing a successful delivery."""

from pydantic import JsonValue
from sqlalchemy import case, func, select, true
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import (
    reply_receipt,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.optional_sources import (
    has_optional,
    required_targets,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.report_sources import (
    current_report_sources,
    live_owner,
    newer_report_exists,
    registered_location,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    plan_edges,
    plan_outcomes,
    target_resolutions,
    transitions,
    work_items,
    workspace_reports,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import database_epoch
from zeekagent.domain.hyper_inquiries import PROGRESS_EXCERPT_LENGTH, HyperProgressReportPreview
from zeekagent.domain.hyper_synthesis import HyperSettledWorkspace
from zeekagent.domain.hyper_tasks import HyperDeliveryReference
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import SCENARIO_GAP_PREFIX, SCENARIO_GAP_SUFFIX


def _work_status(run: RowMapping, reply: HyperDeliveryReference | None) -> str:
    status: str = run.status
    if status in {"failed", "cancelled"}:
        return status
    if reply is None:
        return "unavailable"
    return "incomplete" if reply.user_ended else reply.verification_status


async def _current_blockers(conn: AsyncConnection, run_ids: list[str]) -> dict[str, str]:
    if not run_ids:
        return {}
    run = runs.c
    phase = func.json_each(run.snapshot_json, "$.phases").table_valued("key", "value")
    latest = (
        select(
            run.id.label("run_id"),
            phase.c.value,
            func.row_number()
            .over(partition_by=run.id, order_by=phase.c.key.desc())
            .label("position"),
        )
        .select_from(runs.join(phase, true()))
        .where(
            run.id.in_(run_ids),
            func.json_extract(phase.c.value, "$.generation") == run.generation,
            func.json_extract(phase.c.value, "$.phase") == "verify",
        )
        .subquery()
    )
    check = func.json_each(latest.c.value, "$.details.reports").table_valued("key", "value")
    report = func.json_extract(check.c.value, "$.report")
    item = func.json_each(report, "$.acceptance_items").table_valued("key", "value")
    verdict = func.json_extract(report, "$.status")
    item_status = func.json_extract(item.c.value, "$.status")
    issue = (
        select(func.json_extract(item.c.value, "$.evidence"))
        .where(item_status.in_(("failed", "blocked")))
        .order_by(case((item_status == "failed", 0), else_=1), item.c.key)
        .limit(1)
        .correlate(check)
        .scalar_subquery()
    )
    # The preserved evidence may describe a success even when the observation
    # lacked an admissible scenario. Explain that gap only for a blocked report.
    # A demonstrated failure must still lead with the actual failed observation.
    summary = func.json_extract(report, "$.summary")
    reason = case(
        (
            (verdict == "blocked")
            & (func.instr(summary, SCENARIO_GAP_PREFIX) > 0)
            & (func.instr(summary, SCENARIO_GAP_SUFFIX) > func.instr(summary, SCENARIO_GAP_PREFIX)),
            "Some observations lack a complete verification scenario and matching assertions.",
        ),
        else_=func.coalesce(issue, summary),
    )
    rows = await conn.execute(
        select(
            latest.c.run_id,
            func.substr(reason, 1, 361),
        )
        .select_from(latest.join(check, true()))
        .where(
            latest.c.position == 1,
            func.json_extract(check.c.value, "$.required") == 1,
            func.coalesce(func.json_extract(check.c.value, "$.stale"), 0) == 0,
            verdict.in_(("failed", "blocked")),
        )
        .order_by(latest.c.run_id, case((verdict == "failed", 0), else_=1), check.c.key)
    )
    result: dict[str, str] = {}
    for run_id, message in rows:
        if message:
            result.setdefault(
                run_id, message if len(message) <= 360 else message[:359].rstrip() + "\u2026"
            )
    return result


async def settled_assessment(
    conn: AsyncConnection, goal: str
) -> tuple[str, list[HyperSettledWorkspace]] | None:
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
    statuses: dict[str, str] = {}
    for run in settled:
        reply, _ = await reply_receipt(conn, run)
        statuses[run.id] = _work_status(run, reply)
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
    blockers = await _current_blockers(
        conn, [run.id for run in settled if statuses[run.id] != "completed"]
    )
    p = workspace_reports.c
    refs = (
        (
            await conn.execute(
                current_report_sources()
                .add_columns(
                    p.id,
                    p.kind,
                    p.version,
                    p.content_digest.label("digest"),
                    p.created_at,
                    func.substr(p.summary, 1, PROGRESS_EXCERPT_LENGTH + 1).label("excerpt"),
                )
                .where(p.objective_id == goal, p.kind == "result", ~newer_report_exists())
                .order_by(p.work_item_id, p.id)
            )
        )
        .mappings()
        .all()
    )
    by_task = {ref.task_id: ref for ref in refs}
    assessments = []
    by_owner = {row.task: row for row in settled}
    for target in targets:
        run = by_owner[target.work_item_id]
        source = by_task.get(run.task)
        preview = None
        if source:
            fields = {key: source[key] for key in HyperProgressReportPreview.model_fields}
            excerpt = source.excerpt
            if len(excerpt) > PROGRESS_EXCERPT_LENGTH:
                fields["excerpt"] = excerpt[: PROGRESS_EXCERPT_LENGTH - 1].rstrip() + "\u2026"
            preview = HyperProgressReportPreview.model_validate(fields)
        assessments.append(
            HyperSettledWorkspace.model_validate(
                {
                    "task_id": run.task,
                    "workspace_name": run.workspace["name"],
                    "status": statuses[run.id],
                    "blocker": blockers.get(run.id),
                    "result": preview,
                }
            )
        )
    digest = content_digest(
        [
            epoch,
            goal,
            revision,
            targets[0].requirements_revision,
            targets[0].control_epoch,
            facts,
            [[ref.task_id, ref.id, ref.version, ref.digest] for ref in refs],
        ]
    )
    return digest, assessments
