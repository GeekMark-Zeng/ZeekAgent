"""Keep a native assignment's original revision and authorize its membership in a later plan."""

from sqlalchemy import String, cast, literal, or_, select
from sqlalchemy.sql import ColumnElement

from zeekagent.modules.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_epoch,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    mandates,
    transitions,
)

RETAIN = "retain_plan_assignment"
RECHECK = "recheck_plan_evidence"
PREFIX = "continued-assignment:"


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
    t, u, m = receipt.c, source.c, grant.c
    history = receipt.join(source, u.id == t.cause_ref)
    if require_active_grant:
        history = history.join(
            grant,
            (m.id == "mandate:" + u.id)
            & (m.objective_id == u.objective_id)
            & (m.issuer_ref == u.id)
            & (m.revocation_epoch == u.control_epoch)
            & (m.status == "active"),
        )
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
