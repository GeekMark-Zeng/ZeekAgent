"""Keep a native assignment's original revision and authorize its membership in a later plan."""

from sqlalchemy import String, and_, case, cast, func, literal, or_, select
from sqlalchemy.sql import ColumnElement, FromClause

from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_epoch,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    mandates,
    transitions,
)

RETAIN = "retain_plan_assignment"
RECHECK = "recheck_plan_evidence"
PREFIX = "continued-assignment:"
QUEUED_SOURCE = "retain_queued_source"
QUEUED_PREFIX = "queued-source:"


def source_grant_for(source: FromClause, grant: FromClause) -> ColumnElement[bool]:
    u, m = source.c, grant.c
    return and_(
        m.id == "mandate:" + u.id,
        m.objective_id == u.objective_id,
        m.issuer_ref == u.id,
        m.revocation_epoch == u.control_epoch,
        m.status == "active",
    )


def execution_source(target: FromClause) -> ColumnElement[str]:
    """An unchanged queued duty can keep its own original configuration and grant."""
    x = target.c
    ticket = transitions.alias("queued_source_receipt")
    source, grant = inputs.alias("queued_plan_source"), mandates.alias("queued_plan_grant")
    t, u = ticket.c, source.c
    prior = (
        select(t.cause_ref)
        .select_from(
            ticket.join(source, u.id == x.source_input_id).join(
                grant, source_grant_for(source, grant)
            )
        )
        .where(
            t.id == literal(QUEUED_PREFIX) + x.id,
            t.scope_kind == "work_item",
            t.scope_id == x.work_item_id,
            t.objective_id == x.objective_id,
            t.expected_version == x.version,
            x.state == "registered",
            t.input_revision == x.input_revision,
            t.action == QUEUED_SOURCE,
            t.status == "accepted",
            u.objective_id == x.objective_id,
            u.input_revision == x.input_revision,
            u.issuer_kind == "user",
            u.request_epoch == t.database_epoch,
            t.database_epoch == current_epoch(),
        )
        .correlate_except(ticket, source, grant)
        .scalar_subquery()
    )
    return case(
        (x.input_revision > 1, func.coalesce(prior, x.source_input_id)), else_=x.source_input_id
    )


def continued_instruction() -> ColumnElement[bool]:
    return (
        select(inputs.c.id)
        .where(
            inputs.c.id == transitions.c.cause_ref,
            inputs.c.client_request_id.startswith("acceptance:" + PREFIX),
        )
        .correlate(transitions)
        .exists()
    )


def assignment_in_plan(
    revision: int | ColumnElement[int], *, require_active_grant: bool = True
) -> ColumnElement[bool]:
    a = assignments.c
    receipt = transitions.alias("continued_assignment")
    source = inputs.alias("continued_plan_input")
    grant = mandates.alias("continued_plan_mandate")
    t, u = receipt.c, source.c
    history = receipt.join(source, u.id == t.cause_ref)
    if require_active_grant:
        history = history.join(grant, source_grant_for(source, grant))
    carried = (
        select(t.id)
        .select_from(history)
        .where(
            t.id == literal(PREFIX) + a.id + ":" + cast(revision, String),
            t.action == RETAIN,
            t.status == "accepted",
            t.scope_kind == "work_item",
            t.scope_id == a.work_item_id,
            t.expected_version == a.generation,
            t.input_revision == revision,
            t.database_epoch == current_epoch(),
            t.database_epoch == u.request_epoch,
            t.objective_id == u.objective_id,
            u.input_revision == revision,
            u.issuer_kind == "user",
        )
        .correlate_except(receipt, source, grant)
        .exists()
    )
    return or_(a.input_revision == revision, carried)
