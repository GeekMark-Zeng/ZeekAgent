"""Resume a rejected original batch only when all of its bindings are now provable."""

from sqlalchemy import select
from sqlalchemy.engine import RowMapping

from zeekagent.adapters.storage.internal.persistence.hyperagent.delivery_reporting import (
    record_reporting,
    reporting_records,
    work_from_record,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import file_rules
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    conversation_turns,
    inputs,
    objectives,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction, database_epoch
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.hyper_batch_bindings import bind_batch_sources, independent_factual_order
from zeekagent.domain.hyper_batch_orders import batch_report_range
from zeekagent.domain.hyper_objectives import HyperInputSubmit
from zeekagent.domain.hyper_planning import HyperPlanningOutput
from zeekagent.domain.hyper_reporting import project_text, report_passages
from zeekagent.domain.hyper_source_text import source_passages
from zeekagent.domain.serialization import utc_now


async def recoverable_direct_batch(tx: Transaction, goal: str) -> RowMapping | None:
    t, i, g = transitions.c, inputs.c, objectives.c
    conn = tx.connection
    row = (
        (
            await conn.execute(
                select(transitions, i.text.label("original_text"))
                .join(objectives, g.id == t.objective_id)
                .join(inputs, (i.id == t.cause_ref) & (i.objective_id == g.id))
                .join(jobs, jobs.c.id == t.job_id)
                .where(
                    t.objective_id == goal,
                    t.action == "coordinate_input",
                    t.status == "blocked",
                    t.reason.in_(("source_quote_missing", "invalid_rollup_scope")),
                    t.input_revision == 1,
                    t.database_epoch == await database_epoch(conn),
                    i.request_epoch == t.database_epoch,
                    i.issuer_kind == "user",
                    i.input_revision == 1,
                    g.input_revision == 1,
                    g.context_epoch == jobs.c.payload_json["context_epoch"].as_integer(),
                    g.intent == "active",
                    ~g.review_required,
                    ~select(conversation_turns.c.id)
                    .where(conversation_turns.c.input_id == i.id)
                    .exists(),
                    ~select(file_rules.c.id).where(file_rules.c.objective_id == g.id).exists(),
                    ~select(target_resolutions.c.id)
                    .where(target_resolutions.c.objective_id == g.id)
                    .exists(),
                    ~select(work_items.c.id).where(work_items.c.objective_id == g.id).exists(),
                )
            )
        )
        .mappings()
        .one_or_none()
    )
    if row:
        source, text = row.cause_ref, row.original_text
        records = await reporting_records(conn, goal, [source])
        if independent_factual_order(text, work_from_record(text, records.get(source))):
            return row
    return None


async def recoverable_batch(tx: Transaction, goal: str, revision: int) -> RowMapping | None:
    if revision != 1:
        return None
    t, c, g = transitions.c, conversation_turns.c, objectives.c
    row = (
        (
            await tx.connection.execute(
                select(transitions, c.body, c.proposal)
                .join(objectives, g.id == t.objective_id)
                .join(conversation_turns, (c.input_id == t.cause_ref) & (c.objective_id == g.id))
                .where(
                    t.objective_id == goal,
                    t.action == "coordinate_input",
                    t.input_revision == 1,
                    t.status == "blocked",
                    t.reason.in_(("source_input_missing", "invalid_source_participants")),
                    g.input_revision == 1,
                    g.context_epoch == c.context_epoch,
                    ~g.review_required,
                    g.intent == "active",
                    c.status == "delegated",
                    ~select(target_resolutions.c.id)
                    .where(target_resolutions.c.objective_id == goal)
                    .exists(),
                    ~select(work_items.c.id).where(work_items.c.objective_id == goal).exists(),
                )
            )
        )
        .mappings()
        .one_or_none()
    )
    if not row or not row.proposal:
        return await recoverable_direct_batch(tx, goal)
    body = HyperInputSubmit.model_validate(row.body)
    if body.continue_from or body.file_handoffs or body.database_epoch != row.database_epoch:
        return None
    source, original = row.cause_ref, body.text
    records = await reporting_records(tx.connection, goal, [source])
    passages = (
        report_passages(original) if source not in records and batch_report_range(original) else []
    )
    work = (
        project_text(original, [(p.start, p.end) for p in passages])
        if passages
        else work_from_record(original, records.get(source))
    )
    try:
        plan = HyperPlanningOutput.model_validate(row.proposal["plan"])
        corrected = bind_batch_sources(plan, original, work)
        claims = corrected.source_assignments or []
        if corrected == plan or any(c.input_revision != revision for c in claims):
            return None
        source_passages(work, claims)
    except (ValueError, ServiceError):
        return None
    await record_reporting(
        tx.connection, goal, source, revision, body, passages, utc_now().isoformat()
    )
    return row
