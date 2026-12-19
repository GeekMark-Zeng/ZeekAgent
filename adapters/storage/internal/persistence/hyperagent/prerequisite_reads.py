"""Check a recipient's actual reads and the versions forwarded through the current plan."""

from sqlalchemy import and_, or_, select
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import CTE

from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import (
    consumptions,
    granted_outputs,
    publication_sources,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    dependencies,
    plan_edges,
    plan_outcomes,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.work_plan import node_at
from zeekagent.adapters.storage.internal.persistence.run_tables import runs


def recipient_has_read(
    task: str | ColumnElement[str], handoff: ColumnElement[str]
) -> ColumnElement[bool]:
    return (
        select(consumptions.c.id)
        .select_from(
            assignments.join(
                runs,
                and_(
                    runs.c.id == assignments.c.run_id, runs.c.generation == assignments.c.generation
                ),
            ).join(
                consumptions,
                and_(
                    consumptions.c.run_id == runs.c.id,
                    consumptions.c.generation == runs.c.generation,
                    consumptions.c.session_id == runs.c.session_id,
                ),
            )
        )
        .where(
            assignments.c.work_item_id == task,
            assignments.c.status == "active",
            consumptions.c.handoff_id == handoff,
        )
        .correlate_except(assignments, runs, consumptions)
        .exists()
    )


def incomplete_handoffs(
    objective: str, revision: int, necessary: CTE | None = None
) -> ColumnElement[bool]:
    edge, dependency = plan_edges.c, dependencies.c
    onward = plan_edges.alias("onward_edge")
    output = dependencies.alias("onward_delivery")
    # A later read cannot retroactively add an input to a file already forwarded to a peer.
    recorded = (
        select(publication_sources.c.handoff_id)
        .where(
            publication_sources.c.publication_id == granted_outputs.c.publication_id,
            publication_sources.c.publication_version == granted_outputs.c.publication_version,
            publication_sources.c.handoff_id == dependency.result_ref,
        )
        .correlate(granted_outputs, dependencies)
        .exists()
    )
    forwarded = (
        select(onward.c.id)
        .select_from(
            onward.join(output, output.c.id == onward.c.dependency_id).join(
                granted_outputs, granted_outputs.c.handoff_id == output.c.result_ref
            )
        )
        .where(
            onward.c.objective_id == edge.objective_id,
            onward.c.input_revision == edge.input_revision,
            onward.c.upstream_index == edge.downstream_index,
            ~recorded,
        )
        .correlate(plan_edges, dependencies)
    )
    if necessary is not None:
        forwarded = forwarded.where(
            onward.c.downstream_index.in_(select(necessary.c.proposal_index))
        )
    missing = (
        select(edge.id)
        .select_from(plan_edges.outerjoin(dependencies, dependency.id == edge.dependency_id))
        .where(
            edge.objective_id == objective,
            edge.input_revision == revision,
            or_(
                dependency.status.is_distinct_from("available"),
                ~recipient_has_read(dependency.downstream_id, dependency.result_ref),
                forwarded.exists(),
            ),
        )
    )
    if necessary is not None:
        missing = missing.where(edge.downstream_index.in_(select(necessary.c.proposal_index)))
    return missing.exists()


def unread_inputs() -> ColumnElement[bool]:
    w = work_items.c
    node = plan_outcomes.alias("revised_recipient")
    return (
        select(plan_edges.c.id)
        .select_from(
            node.join(plan_edges, node_at(node, "downstream_index")).outerjoin(
                dependencies, dependencies.c.id == plan_edges.c.dependency_id
            )
        )
        .where(
            node.c.objective_id == w.objective_id,
            node.c.input_revision == w.input_revision,
            node.c.requirement_id == w.goal_ref,
            ~recipient_has_read(w.id, dependencies.c.result_ref),
        )
        .correlate(work_items)
        .exists()
    )
