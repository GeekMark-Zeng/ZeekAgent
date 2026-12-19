"""Resolve directed file designations against registered and partially known plan edges."""

from collections import defaultdict
from typing import Any

from sqlalchemy import and_, case, insert, or_, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import Select

from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_membership import (
    PREFIX,
    RETAIN_FILE,
    retained_dependency,
    retained_for_item,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_rules import supersede_rules
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import (
    file_rules,
    granted_outputs,
    publications,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    superseded_publication,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_changes import (
    retain_pending_revalidation,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_grants import (
    active_source_mandate,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    dependencies,
    inputs,
    mandates,
    plan_edges,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.work_plan import node_at
from zeekagent.domain.hyper_handoffs import HyperFileHandoff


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
            publications.c.input_revision,
            assignments.c.mandate_revision,
        )
        .select_from(
            work_items.join(publications, publications.c.work_item_id == work_items.c.id).join(
                assignments, assignments.c.id == publications.c.assignment_id
            )
        )
        .where(
            work_items.c.objective_id == objective,
            publications.c.input_revision <= revision,
            work_items.c.input_revision == revision,
            ~superseded_publication,
        )
    )
    if producer_workspace is not None:
        files = files.where(work_items.c.workspace_id == producer_workspace)
    outputs = {(r.work_item_id, r.path): r for r in (await conn.execute(files)).mappings()}
    if not outputs:
        return []
    matches = []
    for rule, edge in await rule_directions(conn, objective, revision, producer_workspace):
        output = outputs.get((edge.upstream_id, rule.path))
        if output is not None and (
            output.input_revision == revision
            or (rule.bound == edge.id and rule.input_revision <= output.input_revision)
        ):
            matches.append((rule, edge, output))
    return matches


async def rule_directions(
    conn: AsyncConnection, objective: str, revision: int, producer_workspace: str | None = None
) -> list[tuple[RowMapping, RowMapping]]:
    rules = (
        select(
            file_rules.c.id,
            file_rules.c.version,
            file_rules.c.producer_workspace_id,
            file_rules.c.recipient_workspace_id,
            file_rules.c.required_result,
            file_rules.c.path,
            file_rules.c.input_id,
            inputs.c.input_revision,
            case((inputs.c.input_revision < revision, retained_dependency(revision))).label(
                "bound"
            ),
        )
        .join(inputs, inputs.c.id == file_rules.c.input_id)
        .where(
            file_rules.c.objective_id == objective,
            inputs.c.input_revision <= revision,
            file_rules.c.status == "active",
        )
    )
    if producer_workspace is not None:
        rules = rules.where(file_rules.c.producer_workspace_id == producer_workspace)
    designations = [
        r for r in (await conn.execute(rules)).mappings() if r.input_revision == revision or r.bound
    ]
    if not designations:
        return []

    edges = plan_directions(objective, revision)
    if any(rule.bound for rule in designations):
        edges = edges.outerjoin(
            granted_outputs, granted_outputs.c.handoff_id == dependencies.c.result_ref
        ).add_columns(
            granted_outputs.c.rule_id.label("issued_rule"),
            granted_outputs.c.rule_version.label("issued_rule_version"),
            granted_outputs.c.publication_id.label("issued_file"),
            granted_outputs.c.publication_version.label("issued_version"),
        )
    if producer_workspace is not None:
        sender = edges.selected_columns.source_workspace
        edges = edges.where(or_(sender.is_(None), sender == producer_workspace))
    # A rule can name a result or leave it open. Index both lookups in one pass.
    by_direction: dict[tuple[str | None, str | None, str | None], RowMapping | None] = {}
    by_id = {}
    for edge in (await conn.execute(edges)).mappings():
        if edge.id:
            by_id[edge.id] = edge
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
        if rule.bound:
            candidate = by_id.get(rule.bound)
            if (
                not candidate
                or (candidate.source_workspace, candidate.target_workspace) != (sender, receiver)
                or (purpose and candidate.required_result != purpose)
            ):
                continue
        else:
            candidate = by_direction.get((sender, receiver, purpose))
            if candidate is None or any(
                key in by_direction
                for key in (
                    (None, receiver, purpose),
                    (sender, None, purpose),
                    (None, None, purpose),
                )
            ):
                continue
        # A second possible file blocks this edge even if only the first file exists today.
        unique[candidate.id] = None if candidate.id in unique else (rule, candidate)
    return [pair for pair in unique.values() if pair is not None]


async def retain_file_directions(
    conn: AsyncConnection, decision: RowMapping, prior: int | None, items: set[str], now: str
) -> bool:
    goal, revision, epoch = (
        decision["objective_id"],
        decision["input_revision"],
        decision["database_epoch"],
    )
    f, u = file_rules.c, inputs.c
    prior_sources = (
        await conn.execute(
            select(
                f.input_id,
                (
                    (mandates.c.id.is_not(None))
                    & (u.request_epoch == epoch)
                    & (u.input_revision >= restore_input_floor(goal))
                ).label("authorized"),
            )
            .distinct()
            .join(inputs, u.id == f.input_id)
            .outerjoin(mandates, active_source_mandate)
            .where(
                f.objective_id == goal,
                u.objective_id == goal,
                f.status == "active",
                u.issuer_kind == "user",
                u.input_revision < revision,
            )
        )
    ).all()
    if not prior_sources:
        return False
    originals = {source for source, authorized in prior_sources if authorized}
    kept = False
    if prior and originals:
        current = dict(
            (
                await conn.execute(
                    select(plan_edges.c.dependency_id, plan_edges.c.id).where(
                        plan_edges.c.objective_id == goal,
                        plan_edges.c.input_revision == revision,
                        plan_edges.c.dependency_id.is_not(None),
                    )
                )
            )
            .tuples()
            .all()
        )
        records = [
            dict(
                id=f"{PREFIX}{rule.id}:{revision}",
                objective_id=goal,
                scope_kind="dependency",
                scope_id=edge.id,
                cause_ref=decision["cause_ref"],
                expected_version=rule.version,
                input_revision=revision,
                database_epoch=epoch,
                action=RETAIN_FILE,
                coordinator_binding_snapshot={"edge": current[edge.id]},
                status="accepted",
                created_at=now,
                updated_at=now,
            )
            for rule, edge in await rule_directions(conn, goal, prior)
            if rule.input_id in originals
            and edge.id in current
            and edge.upstream_id in items
            and edge.downstream_id in items
        ]
        if records:
            await conn.execute(insert(transitions), records)
            await retain_pending_revalidation(conn, goal, prior, revision, items, epoch, now)
            kept = True
    await supersede_rules(conn, goal, now, stale_for=revision)
    return kept


def plan_directions(objective: str, revision: int) -> Select[tuple[Any, ...]]:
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
    w, t, f, u = work_items.c, target_resolutions.c, file_rules.c, inputs.c
    direct = (f.input_id == input_id) & (u.input_revision == w.input_revision)
    rows = await conn.execute(
        select(*(f[name] for name in HyperFileHandoff.model_fields), direct.label("direct"))
        .select_from(
            work_items.join(file_rules, f.objective_id == w.objective_id).join(
                inputs, u.id == f.input_id
            )
        )
        .where(
            w.id == item,
            w.workspace_id == workspace,
            f.status == "active",
            (f.producer_workspace_id == workspace) | (f.recipient_workspace_id == workspace),
            direct
            | ((u.input_revision < w.input_revision) & retained_for_item(w.input_revision, item)),
        )
        .order_by(u.input_revision, f.ordinal)
    )
    rules: list[dict[str, str | None]] = []
    pinned: list[dict[str, str | None]] = []
    for row in rows.mappings():
        (rules if row.direct else pinned).append(
            {name: row[name] for name in HyperFileHandoff.model_fields}
        )
    if not rules:
        return pinned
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
        return [*pinned, *rules]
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
    result = pinned
    for rule in rules:
        outward = rule["producer_workspace_id"] == workspace
        role = "producer" if outward else "recipient"
        other = rule["recipient_workspace_id"] if outward else rule["producer_workspace_id"]
        outcome = rule["required_result"]
        if (owners[role, other, outcome] | owners[role, None, outcome]) == {item}:
            result.append(rule)
    return result
