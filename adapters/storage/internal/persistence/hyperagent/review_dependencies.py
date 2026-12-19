"""Apply a cited change while preserving native execution and file history."""

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.dependency_options import (
    DependencyOptions,
    participant,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_membership import (
    publication_in_plan,
    retained_dependency,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_publication import (
    attach_publications,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import (
    file_rules,
    granted_outputs,
    publications,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_changes import (
    REVALIDATE,
    record_replacement,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    dependencies,
    handoffs,
    plan_edges,
    plan_outcomes,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.work_plan import (
    bind_dependencies,
    refresh_readiness,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.hyper_inquiries import (
    HyperDependencyChange,
    HyperReportReference,
    ProposedDependencyChange,
)
from zeekagent.domain.hyper_plan_graph import validate_dependencies
from zeekagent.domain.hyper_planning import HyperPlanDependency
from zeekagent.domain.serialization import new_id, utc_now


async def revise_running_delivery(
    conn: AsyncConnection,
    item: str,
    goal: str,
    plan: int,
    review: str,
    epoch: str,
    version: int,
    now: str,
) -> None:
    ticket = dict(
        objective_id=goal,
        cause_ref="dependency-review:" + review,
        input_revision=plan,
        database_epoch=epoch,
        created_at=now,
        updated_at=now,
    )
    await conn.execute(
        insert(transitions).values(
            **ticket,
            id=new_id("hrevalidate"),
            scope_kind="work_item",
            scope_id=item,
            expected_version=version,
            action=REVALIDATE,
            status="pending",
        )
    )
    prior = (
        await conn.execute(
            select(publications.c.id, publications.c.version).where(
                publications.c.work_item_id == item, publication_in_plan(goal, plan)
            )
        )
    ).all()
    if prior:
        await conn.execute(
            insert(transitions),
            [
                dict(
                    **ticket,
                    id=new_id("hchange"),
                    scope_kind="publication",
                    scope_id=r.id,
                    expected_version=r.version,
                    action="supersede_publication",
                    status="accepted",
                )
                for r in prior
            ],
        )
    invalidated = (
        await conn.scalars(
            update(handoffs)
            .where(
                handoffs.c.producer_item_id == item,
                handoffs.c.status == "active",
                handoffs.c.id.in_(
                    select(granted_outputs.c.handoff_id)
                    .join(file_rules, file_rules.c.id == granted_outputs.c.rule_id)
                    .where(
                        (granted_outputs.c.input_revision == plan)
                        | (retained_dependency(plan) == handoffs.c.dependency_id)
                    )
                    .correlate(handoffs)
                ),
            )
            .values(status="superseded", updated_at=now, version=handoffs.c.version + 1)
            .returning(handoffs.c.id)
        )
    ).all()
    for previous in invalidated:
        await record_replacement(conn, goal, plan, previous, review, now)


async def apply_dependencies(
    tx: Transaction,
    goal: str,
    plan: int,
    epoch: str,
    review: str,
    options: DependencyOptions,
    changes: list[ProposedDependencyChange],
    reports: list[HyperReportReference],
) -> list[HyperDependencyChange]:
    conn, e, w = tx.connection, plan_edges.c, work_items.c
    selected = [options.offered[c.option_id] for c in changes]
    removing = [c.edge for c in selected if c.edge is not None]
    retired = {edge.id for edge in removing}
    graph = [
        HyperPlanDependency(
            upstream_index=edge.upstream_index,
            downstream_index=edge.downstream_index,
            required_result=edge.required_result,
        )
        for edge in options.graph
        if edge.id not in retired
    ]
    records, receipts = [], []
    for choice, proposal in zip(changes, selected, strict=True):
        identity = proposal.retained_edge or new_id("hplanedge")
        if not proposal.retained_edge:
            new_edge = HyperPlanDependency(
                upstream_index=proposal.supplier.proposal_index,
                downstream_index=proposal.recipient.proposal_index,
                required_result=proposal.result,
            )
            graph.append(new_edge)
            records.append(
                dict(id=identity, objective_id=goal, input_revision=plan, **new_edge.model_dump())
            )
        receipts.append(
            HyperDependencyChange(
                edge_id=identity,
                rule_id=proposal.rule.id,
                required_result=proposal.result,
                supplier=participant(proposal.supplier),
                recipient=participant(proposal.recipient),
                previous_supplier=participant(proposal.previous) if proposal.previous else None,
                previous_edge_id=proposal.edge.id if proposal.edge is not None else None,
                source_report_id=reports[choice.source_number - 1].id,
            )
        )
    size = await conn.scalar(
        select(func.count())
        .select_from(plan_outcomes)
        .where(plan_outcomes.c.objective_id == goal, plan_outcomes.c.input_revision == plan)
    )
    validate_dependencies(int(size or 0), graph)
    now = utc_now().isoformat()
    if removing:
        await conn.execute(delete(plan_edges).where(e.id.in_(retired)))
        await conn.execute(
            update(dependencies)
            .where(dependencies.c.id.in_([edge.dependency_id for edge in removing]))
            .values(status="superseded", updated_at=now, version=dependencies.c.version + 1)
        )
    if records:
        await conn.execute(insert(plan_edges), records)
        await bind_dependencies(conn, goal, plan)
    new_inputs = {c.recipient.id for c in selected if not c.retained_edge}
    for consumer in {c.recipient.id: c.recipient for c in selected}.values():
        values = {"updated_at": now, "version": w.version + 1}
        if consumer.session_id and consumer.id in new_inputs:
            await revise_running_delivery(
                conn, consumer.id, goal, plan, review, epoch, consumer.version, now
            )
            values["dispatch_state"] = "awaiting_revalidation"
        await conn.execute(update(work_items).where(w.id == consumer.id).values(**values))
        await conn.execute(
            insert(transitions).values(
                id=new_id("hchange"),
                objective_id=goal,
                scope_kind="work_item",
                scope_id=consumer.id,
                cause_ref=review,
                expected_version=options.manifest_revision + 1,
                input_revision=plan,
                database_epoch=epoch,
                action="revise_dependencies",
                status="accepted",
                created_at=now,
                updated_at=now,
            )
        )
    await attach_publications(conn, goal, plan)
    await refresh_readiness(conn, goal, plan)
    return receipts
