"""Read the pinned Workspace Agent replies for one page of delivered instructions."""

from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    messages,
    sessions,
    turns,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import (
    matches_work_item_assignment,
    observed_reply_digest,
    reply_messages,
    response_receipts,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.report_sources import report_rows
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    task_requires_review,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    objectives,
    work_items,
    workspace_reports,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.domain.hyper_tasks import INSTRUCTION_REPLY_LENGTH, HyperInstructionReply


def compact_excerpt(value: str | None) -> str:
    text = (value or "").strip()
    if len(text) <= INSTRUCTION_REPLY_LENGTH:
        return text
    return text[: INSTRUCTION_REPLY_LENGTH - 1].rstrip() + "\u2026"


async def instruction_replies(
    conn: AsyncConnection, task: str, turn_ids: set[str]
) -> dict[str, HyperInstructionReply]:
    t, r, a, w, s = turns.c, runs.c, assignments.c, work_items.c, sessions.c
    phases = func.json_each(r.snapshot_json, "$.phases").table_valued("key", "value")
    response_phases = (
        select(
            r.id.label("run_id"),
            r.session_id,
            r.turn_id,
            r.generation,
            phases.c.value.label("phase"),
            func.row_number()
            .over(partition_by=r.id, order_by=phases.c.key.desc())
            .label("position"),
        )
        .select_from(
            turns.join(runs, r.id == t.effective_run_id)
            .join(assignments, (a.run_id == r.id) & (a.generation == r.generation))
            .join(work_items, w.id == a.work_item_id)
            .join(objectives, objectives.c.id == w.objective_id)
            .join(sessions, (s.id == w.session_id) & (s.workspace_id == w.workspace_id))
            .join(workspaces, workspaces.c.id == s.workspace_id)
            .join(phases, true())
        )
        .where(
            t.id.in_(turn_ids),
            t.session_id == s.id,
            r.session_id == t.session_id,
            r.turn_id == t.id,
            w.id == task,
            s.deleted_at.is_(None),
            workspaces.c.deleted_at.is_(None),
            ~task_requires_review(),
            a.run_limit_ref == r.snapshot_json["execution_limit_ref"].as_string(),
            matches_work_item_assignment(w.id, w.development_id),
            func.json_extract(phases.c.value, "$.generation") == r.generation,
            func.json_extract(phases.c.value, "$.phase") == "response",
        )
        .subquery()
    )
    phase = response_phases.c
    receipts = (
        response_receipts(
            response_phases, phase.run_id, phase.session_id, phase.turn_id, phase.generation
        )
        .where(phase.position == 1)
        .subquery()
    )
    reply, message, report = receipts.c, messages.c, workspace_reports.c
    blocks = func.json_each(message.content_json).table_valued("key", "value")
    block_text = func.json_extract(blocks.c.value, "$.text")
    excerpt = (
        select(func.substr(func.ltrim(block_text), 1, INSTRUCTION_REPLY_LENGTH + 1))
        .where(func.json_extract(blocks.c.value, "$.type") == "text", func.trim(block_text) != "")
        .order_by(blocks.c.key)
        .limit(1)
        .correlate(messages)
        .scalar_subquery()
    )
    summary = (
        report_rows()
        .where(
            report.work_item_id == task,
            report.run_id == reply.run_id,
            report.generation == reply.generation,
            report.kind == "result",
        )
        .with_only_columns(func.substr(func.ltrim(report.summary), 1, INSTRUCTION_REPLY_LENGTH + 1))
        .order_by(report.created_at.desc(), report.id.desc())
        .limit(1)
        .correlate(receipts)
        .scalar_subquery()
    )
    query = (
        reply_messages(
            reply.run_id,
            reply.session_id,
            reply.turn_id,
            reply.generation,
            source=receipts.join(messages, message.id == reply.message),
        )
        .add_columns(
            reply.turn_id,
            reply.run_id,
            reply.generation,
            message.updated_at.label("replied_at"),
            excerpt.label("excerpt"),
            summary.label("summary"),
        )
        .where(
            reply.verification.in_(("completed", "incomplete", "not_applicable")),
            or_(
                and_(message.version == reply.version, message.content_digest == reply.digest),
                and_(
                    reply.version.is_(None),
                    reply.digest.is_(None),
                    observed_reply_digest(reply.run_id, reply.generation),
                ),
            ),
        )
    )
    return {
        row.turn_id: HyperInstructionReply(
            run_id=row.run_id,
            generation=row.generation,
            message_id=row.id,
            message_version=row.version,
            message_digest=row.content_digest,
            replied_at=row.replied_at,
            excerpt=compact_excerpt(row.excerpt),
            summary=compact_excerpt(row.summary) or None,
        )
        for row in await conn.execute(query)
    }
