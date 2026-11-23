"""Resolve directed file designations against registered and partially known plan edges."""

from collections import defaultdict

from sqlalchemy import and_, or_, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_rules import designated_files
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

    edges = plan_directions(objective, revision)
    if producer_workspace is not None:
        sender = edges.selected_columns.source_workspace
        edges = edges.where(or_(sender.is_(None), sender == producer_workspace))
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


def plan_directions(objective: str, revision: int):
    source, target = (
        target_resolutions.alias("source_node"),
        target_resolutions.alias("target_node"),
    )
    producer, recipient = work_items.alias("source_item"), work_items.alias("target_item")
    return (
        select(
            producer.c.workspace_id.label("source_workspace"),
            recipient.c.workspace_id.label("target_workspace"),
            producer.c.id.label("producer"),
            recipient.c.id.label("recipient"),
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


async def work_item_files(
    conn: AsyncConnection, item: str, workspace: str, input_id: str
) -> list[dict[str, str | None]]:
    rules = await designated_files(conn, input_id, workspace=workspace)
    if not rules:
        return []
    w, t = work_items.c, target_resolutions.c
    peer = work_items.alias("other_candidate")
    another = (
        select(t.id)
        .select_from(target_resolutions.outerjoin(peer, peer.c.id == t.work_item_id))
        .where(
            t.objective_id == w.objective_id,
            t.input_revision == w.input_revision,
            t.work_item_id.is_distinct_from(item),
            or_(t.work_item_id.is_(None), peer.c.workspace_id == workspace),
        )
        .correlate(work_items)
        .exists()
    )
    current = (
        await conn.execute(
            select(w.objective_id, w.input_revision, another.label("multiple")).where(
                w.id == item, w.workspace_id == workspace
            )
        )
    ).first()
    if current is None:
        return []
    if not current.multiple:
        return rules
    # Only an identifiable work item in a shared workspace gets the file instructions.
    edges = plan_directions(current.objective_id, current.input_revision)
    columns = edges.selected_columns
    edges = edges.where(
        or_(
            columns.source_workspace == workspace,
            columns.target_workspace == workspace,
            columns.source_workspace.is_(None),
            columns.target_workspace.is_(None),
        )
    )
    purposes = {r["required_result"] for r in rules}
    if None not in purposes:
        edges = edges.where(columns.required_result.in_(purposes))
    owners: dict[tuple[str, str | None, str | None], set[str | None]] = defaultdict(set)
    for edge in await conn.execute(edges):
        for purpose in (edge.required_result, None):
            if edge.source_workspace in (workspace, None):
                owners["producer", edge.target_workspace, purpose].add(edge.producer)
            if edge.target_workspace in (workspace, None):
                owners["recipient", edge.source_workspace, purpose].add(edge.recipient)
    result = []
    for rule in rules:
        outward = rule["producer_workspace_id"] == workspace
        role = "producer" if outward else "recipient"
        other = rule["recipient_workspace_id"] if outward else rule["producer_workspace_id"]
        outcome = rule["required_result"]
        if (owners[role, other, outcome] | owners[role, None, outcome]) == {item}:
            result.append(rule)
    return result
