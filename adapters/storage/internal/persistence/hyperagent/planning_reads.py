"""Shared, snapshot-bound planning receipts for goals, input history and conversation pages."""

from typing import Any

from sqlalchemy import JSON, String, case, func, null, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.sql import ColumnElement, Join

from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    transitions,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs, plan_headings
from zeekagent.domain.hyper_planning import HyperPlanningReceipt, PlanView


def input_decision() -> ColumnElement[bool]:
    return (
        (transitions.c.scope_kind == "objective")
        & (transitions.c.scope_id == inputs.c.objective_id)
        & (transitions.c.cause_ref == inputs.c.id)
        & (transitions.c.action == "coordinate_input")
        & (transitions.c.input_revision == inputs.c.input_revision)
    )


def latest_decision() -> Join:
    return (
        objectives.outerjoin(
            inputs,
            (inputs.c.objective_id == objectives.c.id)
            & (inputs.c.input_revision == objectives.c.input_revision)
            & (inputs.c.issuer_kind == "user"),
        )
        .outerjoin(transitions, input_decision())
        .outerjoin(jobs, jobs.c.id == transitions.c.job_id)
    )


def input_decisions() -> Join:
    return inputs.outerjoin(transitions, input_decision()).outerjoin(
        jobs, jobs.c.id == transitions.c.job_id
    )


def planning_fields(view: PlanView) -> tuple[ColumnElement[Any], ...]:
    proposed = transitions.c.status == "proposed"
    snapshot = jobs.c.snapshot_json
    return (
        transitions.c.input_revision.label("planning_revision"),
        transitions.c.status,
        transitions.c.reason,
        transitions.c.job_id,
        transitions.c.coordinator_binding_snapshot["model_ref"].as_string().label("planning_model"),
        transitions.c.coordinator_binding_snapshot["provider_name"]
        .as_string()
        .label("provider_name"),
        case(
            (
                proposed
                & (
                    func.json_type(transitions.c.coordinator_binding_snapshot, "$.fallbacks")
                    == "array"
                ),
                func.json_extract(snapshot, "$.result.fallback", type_=JSON),
            )
        ).label("planning_fallback"),
        jobs.c.status.label("job_status"),
        jobs.c.updated_at.label("job_updated_at"),
        (
            case((proposed, func.json_extract(snapshot, "$.result.plan", type_=JSON)))
            if view == "full"
            else null()
        ).label("plan"),
        (
            case(
                (
                    proposed,
                    select(plan_headings.c.summary)
                    .where(plan_headings.c.id == transitions.c.job_id)
                    .correlate(transitions)
                    .scalar_subquery(),
                )
            )
            if view == "summary"
            else null()
        ).label("plan_summary"),
        case(
            (
                (transitions.c.status == "pending")
                & jobs.c.status.in_(("failed", "recovery_required", "cancelled")),
                func.json_extract(snapshot, "$.diagnostics[0].code", type_=String),
            )
        ).label("failure"),
    )


def planning_receipt(row: RowMapping) -> HyperPlanningReceipt | None:
    status, reason = row["status"], row["reason"]
    fallback = row["planning_fallback"]
    if row["planning_model"] is None and status != "blocked":
        return None
    if status == "pending":
        if row["job_status"] in {"failed", "recovery_required", "cancelled"}:
            status, reason = "blocked", row["failure"] or "coordination_interrupted"
        else:
            status = "planning" if row["job_status"] == "running" else "queued"
    return HyperPlanningReceipt(
        input_revision=row["planning_revision"],
        status=status,
        reason=reason,
        job_id=row["job_id"],
        model_ref=fallback["model_ref"] if fallback else row["planning_model"],
        provider_name=fallback["provider_name"] if fallback else row["provider_name"],
        fallback=fallback,
        responded_at=(
            row["job_updated_at"]
            if status == "proposed" and row["job_status"] == "succeeded"
            else None
        ),
        plan=row["plan"] if status == "proposed" else None,
        summary=row["plan_summary"] if status == "proposed" else None,
    )
