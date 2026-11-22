"""Resolve directed file designations against registered and partially known plan edges."""

from sqlalchemy import and_, or_, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_tables import (
    file_rules,
    publications,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_validity import (
    superseded_publication,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    dependencies,
    inputs,
    plan_edges,
    target_resolutions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.work_plan import node_at


async def matching_publications(
    conn: AsyncConnection, objective: str, revision: int, producer_workspace: str | None
) -> list[tuple[RowMapping, RowMapping, RowMapping]]:
    files = (
        select(
            publications.c.id,
            publications.c.version,
            publications.c.work_item_id,
            publications.c.path,
            publications.c.artifact_id,
            publications.c.digest,
            assignments.c.mandate_revision,
        )
        .select_from(
            work_items.join(publications, publications.c.work_item_id == work_items.c.id).join(
                assignments, assignments.c.id == publications.c.assignment_id
            )
        )
        .where(
            work_items.c.objective_id == objective,
            publications.c.input_revision == revision,
            ~superseded_publication,
        )
    )
    rules = (
        select(
            file_rules.c.id,
            file_rules.c.version,
            file_rules.c.producer_workspace_id,
            file_rules.c.recipient_workspace_id,
            file_rules.c.required_result,
            file_rules.c.path,
        )
        .join(inputs, inputs.c.id == file_rules.c.input_id)
        .where(
            file_rules.c.objective_id == objective,
            inputs.c.input_revision == revision,
            file_rules.c.status == "active",
        )
    )
    if producer_workspace is not None:
        files = files.where(work_items.c.workspace_id == producer_workspace)
        rules = rules.where(file_rules.c.producer_workspace_id == producer_workspace)
    outputs = {(r.work_item_id, r.path): r for r in (await conn.execute(files)).mappings()}
    if not outputs:
        return []
    designations = (await conn.execute(rules)).mappings().all()
    if not designations:
        return []

    source, target = (
        target_resolutions.alias("source_node"),
        target_resolutions.alias("target_node"),
    )
    producer, recipient = work_items.alias("source_item"), work_items.alias("target_item")
    edges = (
        select(
            producer.c.workspace_id.label("source_workspace"),
            recipient.c.workspace_id.label("target_workspace"),
            plan_edges.c.required_result,
            dependencies.c.id,
            dependencies.c.upstream_id,
            dependencies.c.downstream_id,
            dependencies.c.result_ref,
        )
        .select_from(
            plan_edges.join(source, node_at(source, "upstream_index"))
            .join(target, node_at(target, "downstream_index"))
            .outerjoin(producer, producer.c.id == source.c.work_item_id)
            .outerjoin(recipient, recipient.c.id == target.c.work_item_id)
            .outerjoin(
                dependencies,
                and_(
                    dependencies.c.id == plan_edges.c.dependency_id,
                    dependencies.c.upstream_id == producer.c.id,
                    dependencies.c.downstream_id == recipient.c.id,
                ),
            )
        )
        .where(plan_edges.c.objective_id == objective, plan_edges.c.input_revision == revision)
    )
    if producer_workspace is not None:
        edges = edges.where(
            or_(producer.c.id.is_(None), producer.c.workspace_id == producer_workspace)
        )
    # A rule can name a result or leave it open. Index both lookups in one pass.
    by_direction: dict[tuple[str | None, str | None, str | None], RowMapping | None] = {}
    for edge in (await conn.execute(edges)).mappings():
        for result in (edge.required_result, None):
            key = (edge.source_workspace, edge.target_workspace, result)
            by_direction[key] = edge if edge.id and key not in by_direction else None

    unique: dict[str, tuple[RowMapping, RowMapping] | None] = {}
    for rule in designations:
        sender, receiver, purpose = (
            rule.producer_workspace_id,
            rule.recipient_workspace_id,
            rule.required_result,
        )
        candidate = by_direction.get((sender, receiver, purpose))
        if candidate is None or any(
            key in by_direction
            for key in ((None, receiver, purpose), (sender, None, purpose), (None, None, purpose))
        ):
            continue
        # A second possible file blocks this edge even if only the first file exists today.
        unique[candidate.id] = None if candidate.id in unique else (rule, candidate)
    matches = []
    for pair in unique.values():
        if pair:
            rule, edge = pair
            output = outputs.get((edge.upstream_id, rule.path))
            if output is not None:
                matches.append((rule, edge, output))
    return matches
