"""Authorize the original file designation only for its confirmed task pair in this plan."""

from sqlalchemy import String, cast, literal, select
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import ScalarSelect

from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import (
    file_rules,
    publications,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    source_grant_for,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_epoch,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    dependencies,
    inputs,
    mandates,
    plan_edges,
    transitions,
)

RETAIN_FILE = "retain_file_designation"
PREFIX = "continued-file:"


def retained_dependency(revision: int | ColumnElement[int]) -> ScalarSelect[str]:
    rule = file_rules.c
    ticket = transitions.alias("file_membership")
    source, grant = inputs.alias("file_plan_input"), mandates.alias("file_plan_authority")
    t, u = ticket.c, source.c
    edge = plan_edges.alias("retained_file_edge")
    return (
        select(t.scope_id)
        .select_from(
            ticket.join(source, u.id == t.cause_ref)
            .join(grant, source_grant_for(source, grant))
            .join(edge, edge.c.id == t.coordinator_binding_snapshot["edge"].as_string())
        )
        .where(
            t.id == literal(PREFIX) + rule.id + ":" + cast(revision, String),
            t.input_revision == revision,
            t.expected_version == rule.version,
            t.objective_id == rule.objective_id,
            t.scope_kind == "dependency",
            t.action == RETAIN_FILE,
            t.status == "accepted",
            edge.c.objective_id == t.objective_id,
            edge.c.input_revision == t.input_revision,
            edge.c.dependency_id == t.scope_id,
            t.database_epoch == current_epoch(),
            u.request_epoch == t.database_epoch,
            u.objective_id == rule.objective_id,
            u.issuer_kind == "user",
            u.input_revision == revision,
        )
        .correlate_except(ticket, source, grant, edge)
        .scalar_subquery()
    )


def retained_for_item(
    revision: int | ColumnElement[int],
    item: str | ColumnElement[str],
    *,
    producer_only: bool = False,
) -> ColumnElement[bool]:
    edge = dependencies.alias("continued_file_pair")
    member = edge.c.upstream_id == item
    if not producer_only:
        member = member | (edge.c.downstream_id == item)
    return (
        select(edge.c.id)
        .where(
            edge.c.id == retained_dependency(revision),
            edge.c.objective_id == file_rules.c.objective_id,
            member,
        )
        .correlate_except(edge)
        .exists()
    )


def publication_in_plan(
    goal: str | ColumnElement[str], revision: int | ColumnElement[int]
) -> ColumnElement[bool]:
    p, f = publications.c, file_rules.c
    origin = inputs.alias("published_file_designation")
    return (p.input_revision == revision) | (
        select(f.id)
        .join(origin, origin.c.id == f.input_id)
        .where(
            f.status == "active",
            f.objective_id == goal,
            f.path == p.path,
            p.input_revision.between(origin.c.input_revision, revision),
            retained_for_item(revision, p.work_item_id, producer_only=True),
        )
        .correlate_except(file_rules, origin)
        .exists()
    )
