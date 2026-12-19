"""Select only original acceptance passages delivered to the current native recipient."""

from sqlalchemy import and_, case, func, select, true
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
    session_messages,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.optional_sources import (
    optional_span,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_epoch,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_evidence import source_claims
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_replacements import (
    replacement_source,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    dependencies,
    inputs,
    mandates,
    objectives,
    plan_edges,
    source_spans,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import run_inputs, runs
from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.runs import Run


def admitted_plan() -> ColumnElement[bool]:
    # Published delivery uses the objective's current plan. An already running receiver
    # keeps its local obligations while the next coordinator decision is still pending.
    g, w, t = objectives.c, work_items.c, transitions.c
    decisions = (
        select(t.id)
        .where(
            t.objective_id == g.id,
            t.scope_kind == "objective",
            t.scope_id == g.id,
            t.action == "coordinate_input",
            t.database_epoch == current_epoch(),
        )
        .correlate(objectives, work_items)
    )
    pending = decisions.where(t.input_revision == g.input_revision, t.status == "pending").exists()
    superseded = decisions.where(
        t.input_revision > w.input_revision,
        t.input_revision < g.input_revision,
        t.status == "proposed",
    ).exists()
    return (w.input_revision == g.input_revision) | (
        (w.input_revision < g.input_revision) & pending & ~superseded
    )


async def native_source_outcomes(connection: AsyncConnection, run: Run) -> list[AssignedOutcome]:
    limit = run.execution_limit
    if not limit or not limit.source_passages_verified:
        return []
    s, a = source_spans.c, assignments.c
    claims = (
        source_claims(limit.work_item_id, run.session_id, plan_scope=admitted_plan())
        .where(
            ~objectives.c.review_required,
            s.source_revision >= restore_input_floor(s.objective_id),
            ~optional_span(),
            replacement_source().is_(None),
            select(a.id)
            .join(mandates, mandates.c.id == limit.mandate_id)
            .where(
                a.work_item_id == limit.work_item_id,
                a.run_id == run.id,
                a.generation == run.generation,
                a.run_limit_ref == limit.id,
                a.status == "active",
                mandates.c.status == "active",
                mandates.c.version == limit.mandate_revision,
            )
            .exists(),
        )
        .subquery()
    )
    owned, original, msg, version = claims.c, inputs.c, messages.c, message_versions.c
    # New turns cite the original directly. Steering cites its native input first and
    # its original second; verify the applied input and this recipient's delivery together.
    command = inputs.alias("delivered_source_command")
    applied = (
        select(run_inputs.c.id)
        .select_from(
            run_inputs.join(runs, runs.c.id == run_inputs.c.run_id).join(
                command, command.c.run_input_id == run_inputs.c.id
            )
        )
        .where(
            run_inputs.c.id == msg.source_ids[0].as_string(),
            run_inputs.c.status == "applied",
            runs.c.session_id == run.session_id,
            runs.c.turn_id == msg.turn_id,
            command.c.work_item_id == limit.work_item_id,
            command.c.objective_id == owned.objective_id,
            command.c.parent_input_id == owned.source_input_id,
            command.c.issuer_kind == "coordinator",
            command.c.delivery_state == "delivered",
        )
        .correlate(claims, messages)
        .exists()
    )
    blocks = func.json_each(version.snapshot_json["content_blocks"]).table_valued("value")
    text = func.json_extract(blocks.c.value, "$.text")
    # A participant waiting for this producer cannot contribute to joint verification yet.
    members = func.json_each(owned.participant_indices).table_valued("value")
    waiting_for_producer = (
        select(dependencies.c.id)
        .join(plan_edges, plan_edges.c.dependency_id == dependencies.c.id)
        .join(members, members.c.value == plan_edges.c.downstream_index)
        .where(
            dependencies.c.objective_id == owned.objective_id,
            dependencies.c.upstream_id == limit.work_item_id,
            dependencies.c.status == "pending",
            plan_edges.c.objective_id == owned.objective_id,
            plan_edges.c.input_revision == owned.plan_revision,
        )
        .correlate(claims)
        .exists()
    )
    statement = (
        select(
            owned.source_input_id,
            owned.start_offset,
            owned.end_offset,
            text.label("passage"),
            owned.joint_required,
            case((owned.joint_required, waiting_for_producer), else_=False).label("deferred"),
            func.json_array_length(owned.participant_indices).label("participants"),
            case(
                (
                    ~owned.joint_required & (func.json_array_length(owned.participant_indices) > 1),
                    original.text,
                )
            ).label("batch_source"),
        )
        .select_from(
            claims.join(inputs, original.id == owned.source_input_id)
            .join(session_messages, session_messages.c.session_id == run.session_id)
            .join(
                messages,
                and_(
                    msg.id == session_messages.c.message_id,
                    msg.owner_session_id == run.session_id,
                    msg.role == "user",
                    (msg.source_ids[0].as_string() == owned.source_input_id)
                    | ((msg.source_ids[1].as_string() == owned.source_input_id) & applied),
                ),
            )
            .join(
                message_versions, and_(version.message_id == msg.id, version.version == msg.version)
            )
            .join(blocks, true())
        )
        .where(
            original.objective_id == owned.objective_id,
            original.issuer_kind == "user",
            func.json_extract(blocks.c.value, "$.data.kind") == "coordination_source_excerpt",
            func.json_extract(blocks.c.value, "$.data.input_id") == owned.source_input_id,
            func.json_extract(blocks.c.value, "$.data.revision") == owned.source_revision,
            func.json_extract(blocks.c.value, "$.data.start_offset") == owned.start_offset,
            func.json_extract(blocks.c.value, "$.data.end_offset") == owned.end_offset,
            text
            == func.substr(
                original.text, owned.start_offset + 1, owned.end_offset - owned.start_offset
            ),
        )
        .distinct()
        .order_by(owned.source_revision, owned.start_offset, owned.source_input_id)
    )
    rows = (await connection.execute(statement)).all()
    # Publish only after the producer proves its own original duties. The objective still
    # requires the outstanding joint proof, including its original participants and handoff.
    has_local_duty = any(not row.joint_required for row in rows)
    return [
        AssignedOutcome(
            row.source_input_id, row.start_offset, row.end_offset, row.passage
        ).for_participant(
            row.batch_source or "",
            limit.work_item_id,
            1 if row.joint_required else row.participants,
        )
        for row in rows
        if not (has_local_duty and row.deferred)
    ]
