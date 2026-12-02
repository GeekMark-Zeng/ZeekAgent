"""Read a page of one published delivery without substituting a later requirement or reply."""

from sqlalchemy import JSON, func, select, true, type_coerce
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_inquiries import HyperReportReference
from zeekagent.domain.hyper_joint import HyperSourceVersion
from zeekagent.domain.hyper_objectives import HyperDeliveryOutcome, HyperDeliveryOutcomePage
from zeekagent.domain.hyper_requirements import HyperRequirementEvidence
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    messages,
    session_messages,
    workspaces,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_evidence import (
    current_evidence,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    notifications,
    objectives,
    source_spans,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.run_tables import runs


async def verification_summaries(
    conn: AsyncConnection, run_ids: set[str]
) -> dict[tuple[str, str], str]:
    if not run_ids:
        return {}
    phases = func.json_each(runs.c.snapshot_json, "$.phases").table_valued("key", "value")
    phase = type_coerce(phases.c.value, JSON)
    latest = (
        select(phases.c.value)
        .where(
            phase["generation"].as_integer() == runs.c.generation,
            phase["phase"].as_string() == "verify",
        )
        .order_by(phases.c.key.desc())
        .limit(1)
        .correlate(runs)
        .scalar_subquery()
    )
    checks = func.json_each(latest, "$.details.reports").table_valued("key", "value", "type")
    summary = func.json_extract(checks.c.value, "$.report.summary")
    rows = await conn.execute(
        select(runs.c.id, checks.c.key, summary)
        .select_from(runs.join(checks, true()))
        .where(
            runs.c.id.in_(run_ids),
            checks.c.type == "object",
            func.json_type(checks.c.value, "$.report.summary") == "text",
        )
    )
    return {(run, check): text for run, check, text in rows}


async def outcome_page(
    conn: AsyncConnection,
    goal: str,
    delivery: str,
    limit: int,
    cursor: str | None,
) -> HyperDeliveryOutcomePage:
    n, g, s, u, w = notifications.c, objectives.c, source_spans.c, inputs.c, work_items.c
    notice = (
        await conn.execute(
            select(n.status, g.review_required, g.input_revision)
            .join(objectives, g.id == n.objective_id)
            .where(
                n.id == delivery,
                n.objective_id == goal,
                n.subject_kind == "objective",
                n.subject_id == goal,
                n.purpose == "final",
                n.status.in_(("published", "restore_history")),
            )
        )
    ).one_or_none()
    if notice is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "Published delivery not found in this objective.", 404
        )
    scope = await DirectoryCursor.for_query(conn, "delivery_outcomes", goal + ":" + delivery)
    start = int(scope.after(cursor)) if cursor else 0
    entries = func.json_each(n.source_refs, "$.outcomes").table_valued("key", "value")
    ref = type_coerce(entries.c.value, JSON)
    source, left, right = (
        ref["source"].as_string(),
        ref["start"].as_integer(),
        ref["end"].as_integer(),
    )
    proof = s.evidence
    m, attached = messages.c, session_messages.c
    attached_reply = (
        select(attached.message_id)
        .select_from(session_messages.join(messages, m.id == attached.message_id))
        .where(
            attached.session_id == w.session_id,
            m.owner_session_id == w.session_id,
            m.id == ref["message_id"].as_string(),
            m.role == "assistant",
            m.status == "completed",
            m.version == proof["message_version"].as_integer(),
            m.content_digest == proof["message_digest"].as_string(),
            attached.frozen_version.is_(None) | (attached.frozen_version == m.version),
        )
        .correlate(work_items, source_spans, entries)
        .exists()
    )
    rows = (
        (
            await conn.execute(
                select(
                    entries.c.key.label("position"),
                    ref["kind"].as_string().label("kind"),
                    ref["requirement"].as_string().label("coordinator_requirement"),
                    source.label("source_input_id"),
                    left.label("start_offset"),
                    right.label("end_offset"),
                    func.substr(u.text, left + 1, right - left).label("requirement"),
                    s.evidence,
                    s.plan_revision,
                    ref["proof_digest"].as_string().label("pinned_digest"),
                    ref["required"].as_boolean().label("required"),
                    ref["state"].as_string().label("published_state"),
                    ref["run_id"].as_string().label("run_id"),
                    ref["generation"].as_integer().label("generation"),
                    ref["message_id"].as_string().label("message_id"),
                    w.session_id,
                    w.workspace_id,
                    workspaces.c.display_name,
                    attached_reply.label("attached"),
                )
                .select_from(
                    notifications.join(entries, true())
                    .outerjoin(
                        inputs,
                        (u.id == source) & (u.objective_id == goal) & (u.issuer_kind == "user"),
                    )
                    .outerjoin(
                        source_spans,
                        (s.source_input_id == u.id)
                        & (s.objective_id == goal)
                        & (s.start_offset == left)
                        & (s.end_offset == right),
                    )
                    .outerjoin(
                        work_items,
                        (w.id == proof["task_id"].as_string()) & (w.objective_id == goal),
                    )
                    .outerjoin(workspaces, workspaces.c.id == w.workspace_id)
                )
                .where(n.id == delivery, entries.c.key.between(start, start + limit))
                .order_by(entries.c.key)
                .limit(limit + 1)
            )
        )
        .mappings()
        .all()
    )
    page = rows[:limit]
    review = bool(notice.review_required or notice.status == "restore_history")
    pinned = [
        row
        for row in page
        if not review
        and row.evidence
        and row.attached
        and content_digest(row.evidence) == row.pinned_digest
        and (row.evidence["run_id"], row.evidence["generation"], row.evidence["message_id"])
        == (row.run_id, row.generation, row.message_id)
    ]
    live = await current_evidence(conn, goal, notice.input_revision, pinned)
    verified = {row.position for row in pinned if (row.source_input_id, row.start_offset) in live}
    summaries = await verification_summaries(
        conn,
        {
            row.run_id
            for row in pinned
            if row.position in verified and row.evidence.get("summary_digest")
        },
    )
    items = []
    for row in page:
        if row.kind == "synthesis":
            from zeekagent.modules.storage.internal.persistence.hyperagent.completion import (
                current_completion,
            )

            current = None if review else await current_completion(conn, goal)
            synthesis = current.synthesis if current and current.id == delivery else None
            items.append(
                HyperDeliveryOutcome(
                    id=delivery + ":synthesis",
                    requirement=row.coordinator_requirement,
                    state="coordinator_verified"
                    if synthesis
                    else "review_required"
                    if review
                    else "evidence_stale",
                    synthesis=synthesis,
                )
            )
            continue
        item = HyperDeliveryOutcome(
            id=f"{row.source_input_id}:{row.start_offset}:{row.end_offset}",
            requirement=row.requirement or "",
            required=row.required is not False,
            state="review_required" if review else "evidence_stale",
        )
        if not review and not item.required and row.published_state == "optional_not_delivered":
            item.state = "optional_not_delivered"
        if row.position in verified:
            evidence = HyperRequirementEvidence.primary_receipt(row.evidence)
            item.state = "joint_verified" if evidence.joint else "local_verified"
            item.reply = HyperReportReference(
                id=evidence.message_id,
                kind="delivery",
                version=evidence.message_version,
                digest=evidence.message_digest,
                workspace_id=row.workspace_id,
                workspace_name=row.display_name,
                task_id=evidence.task_id,
                session_id=row.session_id,
                run_id=evidence.run_id,
                generation=evidence.generation,
            )
            item.check = evidence.check
            item.snapshot_digest = evidence.snapshot_digest
            item.process_ids = evidence.process_ids
            text = summaries.get((row.run_id, evidence.check))
            if text and content_digest(text) == evidence.summary_digest:
                item.verification_summary = text
            if evidence.joint:
                item.joint_check = evidence.joint.check
                item.file_version = HyperSourceVersion.model_validate(
                    evidence.joint.source.model_dump(include=set(HyperSourceVersion.model_fields))
                )
        items.append(item)
    return HyperDeliveryOutcomePage(
        items=items,
        next_cursor=scope.encode(str(rows[limit].position)) if len(rows) > limit else None,
    )
