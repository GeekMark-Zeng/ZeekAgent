"""Compare a directed grant and the exact upstream versions consumed to produce it."""

from sqlalchemy import and_, literal, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, FromClause

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_membership import (
    retained_dependency,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import (
    consumptions,
    file_rules,
    granted_outputs,
    publication_sources,
    publications,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    dependencies,
    handoffs,
    inputs,
    mandates,
    objectives,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.domain.hyper_joint import HyperSourceVersion

superseded_publication = (
    select(transitions.c.id)
    .where(
        transitions.c.scope_kind == "publication",
        transitions.c.scope_id == publications.c.id,
        transitions.c.action == "supersede_publication",
        transitions.c.expected_version == publications.c.version,
    )
    .correlate(publications)
    .exists()
)


producer = work_items.alias("handoff_producer")
recipient = work_items.alias("handoff_recipient")
source_workspace = workspaces.alias("handoff_source_workspace")
destination = workspaces.alias("handoff_destination")

# Keep this a non-materialized select. Lookups from a dependency or manifest start at
# its exact grant primary key and do not walk unrelated workspaces' handoff history.
local_grants = (
    select(
        handoffs.c.id,
        handoffs.c.dependency_id,
        handoffs.c.recipient_item_id,
        handoffs.c.producer_item_id,
        handoffs.c.artifact_ref,
        handoffs.c.artifact_digest.label("digest"),
        handoffs.c.consumption_receipt_ref,
        handoffs.c.purpose,
        granted_outputs.c.publication_id,
        granted_outputs.c.publication_version,
        publications.c.path,
        publications.c.allowed_model_routes,
        mandates.c.id.label("mandate_id"),
        producer.c.objective_id,
        producer.c.input_revision,
    )
    .select_from(
        handoffs.join(granted_outputs, granted_outputs.c.handoff_id == handoffs.c.id)
        .join(publications, publications.c.id == granted_outputs.c.publication_id)
        .join(file_rules, file_rules.c.id == granted_outputs.c.rule_id)
        .join(dependencies, dependencies.c.id == handoffs.c.dependency_id)
        .join(producer, producer.c.id == handoffs.c.producer_item_id)
        .join(recipient, recipient.c.id == handoffs.c.recipient_item_id)
        .join(objectives, objectives.c.id == producer.c.objective_id)
        .join(inputs, inputs.c.id == file_rules.c.input_id)
        .join(mandates, mandates.c.id == "mandate:" + inputs.c.id)
        .join(assignments, assignments.c.id == publications.c.assignment_id)
        .join(runs, runs.c.id == publications.c.run_id)
        .join(sessions, sessions.c.id == producer.c.session_id)
        .join(source_workspace, source_workspace.c.id == producer.c.workspace_id)
        .join(destination, destination.c.id == recipient.c.workspace_id)
    )
    .where(
        handoffs.c.status == "active",
        handoffs.c.purpose == dependencies.c.required_result,
        handoffs.c.permitted_use == ["read"],
        dependencies.c.result_ref == handoffs.c.id,
        dependencies.c.status == "available",
        dependencies.c.objective_id == objectives.c.id,
        dependencies.c.upstream_id == producer.c.id,
        dependencies.c.downstream_id == recipient.c.id,
        file_rules.c.status == "active",
        file_rules.c.version == granted_outputs.c.rule_version,
        file_rules.c.objective_id == objectives.c.id,
        inputs.c.objective_id == objectives.c.id,
        inputs.c.issuer_kind == "user",
        file_rules.c.producer_workspace_id == source_workspace.c.id,
        file_rules.c.recipient_workspace_id == destination.c.id,
        file_rules.c.path == publications.c.path,
        publications.c.work_item_id == producer.c.id,
        publications.c.version == granted_outputs.c.publication_version,
        publications.c.digest == handoffs.c.artifact_digest,
        publications.c.artifact_id == handoffs.c.artifact_ref,
        (
            (inputs.c.input_revision == objectives.c.input_revision)
            & (objectives.c.input_revision == granted_outputs.c.input_revision)
            & (objectives.c.input_revision == publications.c.input_revision)
        )
        | (
            (retained_dependency(objectives.c.input_revision) == dependencies.c.id)
            & (inputs.c.input_revision < objectives.c.input_revision)
            & granted_outputs.c.input_revision.between(
                inputs.c.input_revision, objectives.c.input_revision
            )
            & publications.c.input_revision.between(
                inputs.c.input_revision, objectives.c.input_revision
            )
        ),
        objectives.c.intent != "stopped",
        objectives.c.review_required.is_(False),
        producer.c.intent != "stopped",
        recipient.c.intent != "stopped",
        producer.c.management_state == "managed",
        recipient.c.management_state == "managed",
        producer.c.input_revision == objectives.c.input_revision,
        recipient.c.input_revision == objectives.c.input_revision,
        assignments.c.run_id == runs.c.id,
        assignments.c.generation == runs.c.generation,
        assignments.c.generation == publications.c.generation,
        assignments.c.work_item_id == producer.c.id,
        # A new execution may start before it publishes a revision. The immutable file
        # stays available until its authoritative publication, mandate or source is replaced.
        assignments.c.status.in_(("active", "superseded")),
        mandates.c.status == "active",
        mandates.c.version == handoffs.c.mandate_revision,
        mandates.c.issuer_ref == inputs.c.id,
        mandates.c.revocation_epoch == inputs.c.control_epoch,
        assignments.c.mandate_revision == handoffs.c.mandate_revision,
        runs.c.status == "succeeded",
        runs.c.session_id == sessions.c.id,
        sessions.c.deleted_at.is_(None),
        sessions.c.archived_at.is_(None),
        sessions.c.workspace_id == source_workspace.c.id,
        source_workspace.c.archived_at.is_(None),
        source_workspace.c.deleted_at.is_(None),
        destination.c.archived_at.is_(None),
        destination.c.deleted_at.is_(None),
    )
).subquery("direct_file_grant")

source = local_grants.alias("original_file_grant")
invalid_input = (
    select(literal(1))
    .select_from(publication_sources)
    .where(
        publication_sources.c.publication_id == local_grants.c.publication_id,
        publication_sources.c.publication_version == local_grants.c.publication_version,
        ~select(source.c.id).where(source.c.id == publication_sources.c.handoff_id).exists(),
    )
    .correlate(local_grants)
    .exists()
)
valid_grants = select(local_grants).where(~invalid_input).subquery("current_file_grant")


def stale_execution_input() -> ColumnElement[bool]:
    """Native retries reuse their turn and its actual reads. Revalidation starts a fresh turn."""
    return (
        select(consumptions.c.id)
        .where(
            consumptions.c.turn_id == runs.c.turn_id,
            consumptions.c.session_id == runs.c.session_id,
            ~select(valid_grants.c.id)
            .where(valid_grants.c.id == consumptions.c.handoff_id)
            .exists(),
        )
        .correlate(runs)
        .exists()
    )


async def published_sources(
    connection: AsyncConnection,
    publication: str,
    version: int,
) -> list[HyperSourceVersion]:
    """Resolve only versions actually consumed by this publication, in its caller's snapshot."""
    rows = await connection.execute(
        select(
            handoffs.c.id.label("handoff_id"),
            handoffs.c.producer_item_id.label("producer_task_id"),
            granted_outputs.c.publication_id,
            granted_outputs.c.publication_version,
            handoffs.c.artifact_digest.label("digest"),
            file_rules.c.path,
        )
        .select_from(
            publication_sources.join(handoffs, handoffs.c.id == publication_sources.c.handoff_id)
            .join(granted_outputs, granted_outputs.c.handoff_id == handoffs.c.id)
            .join(file_rules, file_rules.c.id == granted_outputs.c.rule_id)
        )
        .where(
            publication_sources.c.publication_id == publication,
            publication_sources.c.publication_version == version,
        )
        .order_by(handoffs.c.id)
    )
    return [HyperSourceVersion.model_validate(row) for row in rows.mappings()]


def unmet_prerequisite(
    node_table: FromClause, edge_table: FromClause, item_table: FromClause
) -> ColumnElement[bool]:
    return (
        select(literal(1))
        .select_from(
            node_table.join(
                edge_table,
                and_(
                    node_table.c.objective_id == edge_table.c.objective_id,
                    node_table.c.input_revision == edge_table.c.input_revision,
                    node_table.c.proposal_index == edge_table.c.downstream_index,
                ),
            )
        )
        .where(
            node_table.c.objective_id == item_table.c.objective_id,
            node_table.c.input_revision == item_table.c.input_revision,
            node_table.c.requirement_id == item_table.c.goal_ref,
            ~select(valid_grants.c.id)
            .where(valid_grants.c.dependency_id == edge_table.c.dependency_id)
            .exists(),
        )
        .correlate(item_table)
        .exists()
    )
