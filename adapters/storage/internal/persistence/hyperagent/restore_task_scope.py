"""Scope a new instruction to one unchanged responsibility and its registered workspace."""

import json
import sqlite3

from sqlalchemy import String, case, func, literal, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.sql import ColumnElement, Select

from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.domain.serialization import content_digest

CONTINUE_TASK = "continue_restored_task"
CHOICE_PREFIX = "restore-choice:"


def reviewed_tasks(goal: str | ColumnElement[str]) -> ColumnElement[bool]:
    t = transitions.c
    return (
        select(t.id)
        .where(
            t.objective_id == goal,
            t.action == CONTINUE_TASK,
            t.status == "accepted",
            t.scope_kind == "work_item",
            t.database_epoch == current_epoch(),
        )
        .correlate(None)
        .exists()
    )


def current_epoch() -> ColumnElement[str]:
    return (
        select(func.json_extract(service_meta.c.value_json, "$", type_=String))
        .where(service_meta.c.key == "event_epoch")
        .correlate(None)
        .scalar_subquery()
    )


def continued_sources(goal: str | ColumnElement[str]) -> Select[tuple[str]]:
    source, ticket, item = (
        inputs.alias("review_source"),
        transitions.alias("source_choice"),
        work_items.alias("recipient"),
    )
    return (
        select(source.c.id)
        .select_from(
            source.join(
                ticket,
                (
                    ticket.c.id
                    == CHOICE_PREFIX + source.c.request_epoch + ":" + source.c.work_item_id
                )
                & (ticket.c.scope_id == source.c.work_item_id)
                & (ticket.c.objective_id == source.c.objective_id)
                & (ticket.c.input_revision == source.c.input_revision)
                & (ticket.c.coordinator_binding_snapshot["input_id"].as_string() == source.c.id),
            ).join(
                item,
                (item.c.id == ticket.c.scope_id)
                & (item.c.input_revision == ticket.c.input_revision)
                & (item.c.objective_id == ticket.c.objective_id),
            )
        )
        .where(
            source.c.objective_id == goal,
            source.c.issuer_kind == "user",
            source.c.request_epoch == current_epoch(),
            ticket.c.action == CONTINUE_TASK,
            ticket.c.status == "accepted",
            ticket.c.scope_kind == "work_item",
            ticket.c.database_epoch == source.c.request_epoch,
        )
    )


def task_choice() -> ColumnElement[bool]:
    """An accepted receipt applies to one task revision in the currently open database only."""
    receipt = transitions.alias("restore_choice")
    return (
        select(receipt.c.id)
        .where(
            receipt.c.id == literal(CHOICE_PREFIX) + current_epoch() + ":" + work_items.c.id,
            receipt.c.objective_id == objectives.c.id,
            receipt.c.scope_id == work_items.c.id,
            receipt.c.input_revision == work_items.c.input_revision,
            receipt.c.action == CONTINUE_TASK,
            receipt.c.status == "accepted",
            receipt.c.scope_kind == "work_item",
            receipt.c.database_epoch == current_epoch(),
        )
        .correlate(work_items, objectives)
        .exists()
    )


def task_requires_review() -> ColumnElement[bool]:
    return case((objectives.c.review_required, ~task_choice()), else_=False)


def current_task_plan() -> ColumnElement[bool]:
    return case(
        (objectives.c.review_required, task_choice()),
        else_=work_items.c.input_revision == objectives.c.input_revision,
    )


def task_plan_revision() -> ColumnElement[int]:
    # Used alongside task_requires_review when interpreting one task's control revision.
    return case(
        (objectives.c.review_required, work_items.c.input_revision),
        else_=objectives.c.input_revision,
    )


# Called on the backup, on the replaced database, and again inside the admission transaction.
# A missing historical dependency declaration cannot establish independence.
TASK_SCOPE = """
    SELECT w.id, w.objective_id, w.created_at, w.goal_ref, w.workspace_id, w.input_revision,
           w.settings_revision, w.control_epoch, w.execution_settings, req.expected_outcome,
           w.intent, w.management_state, w.dispatch_state, w.closure,
           w.session_id, w.development_id,
           ws.canonical_root, ws.root_identity, ws.location_epoch, ws.archived_at, ws.deleted_at,
           t.id AS placement, t.source_input_id, t.state, t.basis, t.proposal_index,
           u.content_digest, m.status AS mandate_status,
           CASE WHEN receiver.id IS NULL THEN m.permission_ceiling
                WHEN receiver.status=m.status AND receiver.objective_id=m.objective_id
                     AND receiver.work_item_id=w.id AND receiver.issuer_ref=u.id
                     AND receiver.revocation_epoch=m.revocation_epoch
                     AND json_extract(receiver.scope_refs,'$[2].parent_version')=
                         CASE m.status WHEN 'active' THEN m.version
                                       WHEN 'review_required' THEN m.version-1 END
                THEN receiver.permission_ceiling ELSE 'workspace_readonly'
           END AS permission_ceiling,
           m.allowed_model_routes,
           json_type(j.snapshot_json,'$.result.plan.dependencies') AS declaration,
           EXISTS(SELECT 1 FROM zeek_hyper_plan_edges e WHERE e.objective_id=t.objective_id
                  AND e.input_revision=t.input_revision AND e.downstream_index=t.proposal_index)
           OR EXISTS(SELECT 1 FROM zeek_hyper_dependencies d WHERE d.downstream_id=w.id
                     AND d.status!='superseded')
           OR EXISTS(SELECT 1 FROM zeek_hyper_file_rules f WHERE f.objective_id=w.objective_id
                     AND f.input_id=t.source_input_id AND
                         (f.producer_workspace_id=w.workspace_id
                          OR f.recipient_workspace_id=w.workspace_id))
           OR EXISTS(SELECT 1 FROM zeek_hyper_source_spans s,
                         json_each(s.participant_indices) member
                     WHERE s.objective_id=t.objective_id AND s.plan_revision=t.input_revision
                       AND s.joint_required AND member.value=t.proposal_index) AS linked
      FROM zeek_hyper_work_items w
      JOIN zeek_hyper_objectives g ON g.id=w.objective_id
      JOIN zeek_workspaces ws ON ws.id=w.workspace_id
      JOIN zeek_hyper_requirements req ON req.id=w.goal_ref AND req.objective_id=g.id
      JOIN zeek_hyper_target_resolutions t ON t.work_item_id=w.id AND t.objective_id=g.id
           AND t.input_revision=w.input_revision AND json_extract(t.workspace,'$.id')=ws.id
      JOIN zeek_hyper_inputs u ON u.id=t.source_input_id AND u.objective_id=g.id
           AND u.issuer_kind='user' AND u.input_revision=t.input_revision
      JOIN zeek_hyper_mandates m ON m.id='mandate:'||u.id AND m.issuer_ref=u.id
           AND m.objective_id=g.id AND m.revocation_epoch=u.control_epoch
      LEFT JOIN zeek_hyper_mandates receiver ON receiver.id='receiver:'||u.id||':'||w.id
           AND json_extract(m.scope_refs,'$[1].kind')='receiver_directives'
      JOIN zeek_hyper_transitions plan ON plan.scope_kind='objective' AND plan.scope_id=g.id
           AND plan.cause_ref=u.id AND plan.input_revision=t.input_revision
           AND plan.action='coordinate_input' AND plan.status='proposed'
      JOIN zeek_jobs j ON j.id=plan.job_id
"""


def task_scope_digest(row: sqlite3.Row | RowMapping) -> str:
    fields = [
        "id",
        "objective_id",
        "created_at",
        "goal_ref",
        "workspace_id",
        "input_revision",
        "settings_revision",
        "control_epoch",
        "expected_outcome",
        "placement",
        "source_input_id",
        "state",
        "basis",
        "proposal_index",
        "content_digest",
        "permission_ceiling",
        "declaration",
        "linked",
    ]
    return content_digest(
        [
            *[row[key] for key in fields],
            json.loads(row["execution_settings"]),
            json.loads(row["allowed_model_routes"]),
        ]
    )
