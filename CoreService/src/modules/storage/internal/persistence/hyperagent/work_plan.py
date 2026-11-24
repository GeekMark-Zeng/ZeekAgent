"""Versioned delivery requirements and prerequisite edges, including as-yet unassigned outcomes."""

from typing import Any

from sqlalchemy import JSON, and_, bindparam, case, func, insert, literal, or_, select, update
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, FromClause

from zeekagent.domain.hyper_planning import HyperPlanDependency
from zeekagent.domain.hyper_targets import HyperTargetResolution
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_validity import (
    unmet_prerequisite,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    dependencies,
    inputs,
    objectives,
    plan_edges,
    plan_outcomes,
    requirements,
    target_resolutions,
    transitions,
    work_items,
)

QUEUE_STATES = ("registered", "ready", "waiting_dependency")
DEFERRED = "optional_deferred"
UNSTARTED = (*QUEUE_STATES, DEFERRED)
START_DEFERRED = "start_deferred_work"


async def retain_deferred_tasks(
    connection: AsyncConnection, goal: str, now: str, *, except_task: str | None = None
) -> None:
    """Remember which unstarted items were left out of an accepted delivery."""
    g, w = objectives.c, work_items.c
    completed_plan = select(g.input_revision).where(g.id == goal, g.closure == "completed")
    pending = update(work_items).where(
        w.objective_id == goal,
        w.input_revision == completed_plan.scalar_subquery(),
        w.session_id.is_(None),
        w.management_state == "managed",
        w.dispatch_state.in_(QUEUE_STATES),
    )
    if except_task is not None:
        pending = pending.where(w.id != except_task)
    await connection.execute(
        pending.values(
            dispatch_state=DEFERRED,
            ready_since=None,
            version=w.version + 1,
            updated_at=now,
        )
    )


def requested_start_pending(goal: str, revision: int, epoch: str) -> ColumnElement[bool]:
    """Wait for the user's explicit start until it binds a Run or the user ends it."""
    t, w = transitions.c, work_items.c
    return (
        select(t.id)
        .select_from(transitions.join(work_items, w.id == t.scope_id))
        .where(
            t.objective_id == goal,
            t.database_epoch == epoch,
            t.input_revision == revision,
            t.scope_kind == "work_item",
            t.action == "resume",
            t.status == "accepted",
            t.reason == START_DEFERRED,
            w.objective_id == goal,
            w.input_revision == revision,
            w.management_state == "managed",
            w.intent != "stopped",
            w.session_id.is_(None),
            w.dispatch_state != DEFERRED,
        )
        .exists()
    )


def node_at(table: FromClause, index: str) -> ColumnElement[bool]:
    return and_(
        table.c.objective_id == plan_edges.c.objective_id,
        table.c.input_revision == plan_edges.c.input_revision,
        table.c.proposal_index == plan_edges.c[index],
    )


async def reusable_requirement(
    connection: AsyncConnection,
    row: HyperTargetResolution,
    workspace: HyperWorkspaceSummary | None,
    settings: dict[str, object],
    bound_item: str | None,
) -> tuple[str, str | None] | None:
    """Reuse at most one untouched responsibility per node in this revision."""
    available = (
        ~select(plan_outcomes.c.requirement_id)
        .where(
            plan_outcomes.c.objective_id == row.objective_id,
            plan_outcomes.c.input_revision == row.input_revision,
            plan_outcomes.c.requirement_id == requirements.c.id,
        )
        .correlate(requirements)
        .exists()
    )
    matching = select(requirements.c.id).where(
        requirements.c.objective_id == row.objective_id,
        requirements.c.expected_outcome == row.outcome,
        available,
    )
    if bound_item is not None:
        matching = matching.where(requirements.c.owner_item_id == bound_item)
    if workspace:
        same_source_settings = (
            inputs.c.execution_settings == settings
            if settings
            else or_(
                inputs.c.execution_settings.is_(None),
                inputs.c.execution_settings == JSON.NULL,
                inputs.c.execution_settings == {},
            )
        )
        owned = (
            await connection.execute(
                matching.add_columns(work_items.c.id)
                .join(work_items, work_items.c.id == requirements.c.owner_item_id)
                .join(
                    inputs,
                    and_(
                        inputs.c.id == requirements.c.source_input_id,
                        inputs.c.objective_id == requirements.c.objective_id,
                    ),
                )
                .where(
                    work_items.c.workspace_id == workspace.id,
                    work_items.c.input_revision < row.input_revision,
                    work_items.c.intent == "active",
                    work_items.c.management_state == "managed",
                    work_items.c.session_id.is_(None),
                    ~select(target_resolutions.c.id)
                    .where(
                        target_resolutions.c.objective_id == work_items.c.objective_id,
                        target_resolutions.c.work_item_id == work_items.c.id,
                        target_resolutions.c.input_revision == work_items.c.input_revision,
                        target_resolutions.c.basis == "existing_session",
                    )
                    .exists(),
                    ~select(transitions.c.id)
                    .where(transitions.c.id == "adopt:" + work_items.c.id)
                    .exists(),
                    work_items.c.dispatch_state.in_(UNSTARTED),
                    same_source_settings,
                )
                .order_by(work_items.c.input_revision.desc(), work_items.c.id)
                .limit(1)
            )
        ).first()
        if owned:
            return owned[0], owned[1]
    if bound_item is not None:
        return None
    old = plan_outcomes.alias("previous_node")
    unassigned = await connection.scalar(
        matching.join(old, old.c.requirement_id == requirements.c.id)
        .join(
            target_resolutions,
            and_(
                target_resolutions.c.objective_id == old.c.objective_id,
                target_resolutions.c.input_revision == old.c.input_revision,
                target_resolutions.c.proposal_index == old.c.proposal_index,
            ),
        )
        .where(
            requirements.c.owner_item_id.is_(None),
            old.c.input_revision < row.input_revision,
            target_resolutions.c.workspace_reference == row.workspace_reference,
        )
        .order_by(old.c.input_revision.desc(), old.c.proposal_index)
        .limit(1)
    )
    return (unassigned, None) if unassigned else None


async def requirement_for(
    connection: AsyncConnection,
    row: HyperTargetResolution,
    workspace: HyperWorkspaceSummary | None,
    settings: dict[str, object],
    *,
    bound_item: str | None = None,
) -> tuple[str, str | None]:
    if row.input_revision > 1:
        prior = await reusable_requirement(connection, row, workspace, settings, bound_item)
        if prior:
            return prior
    return await create_requirement(connection, row), None


async def create_requirement(connection: AsyncConnection, row: HyperTargetResolution) -> str:
    identifier, now = new_id("requirement"), utc_now().isoformat()
    await connection.execute(
        insert(requirements).values(
            id=identifier,
            objective_id=row.objective_id,
            source_input_id=row.source_input_id,
            input_revision=row.input_revision,
            expected_outcome=row.outcome,
            required=True,
            participant_refs=[],
            evidence_refs=[],
            created_at=now,
            updated_at=now,
        )
    )
    return identifier


async def bind_dependencies(
    connection: AsyncConnection,
    objective: str,
    revision: int,
    *,
    touched: int | None = None,
) -> None:
    """Bind actual task pairs only when both workspace identities have become authoritative."""
    producer, consumer = target_resolutions.alias("producer"), target_resolutions.alias("consumer")
    pairs = (
        select(
            plan_edges.c.id,
            plan_edges.c.required_result,
            producer.c.work_item_id.label("upstream"),
            consumer.c.work_item_id.label("downstream"),
            dependencies.c.id.label("existing"),
            dependencies.c.status,
        )
        .select_from(
            plan_edges.join(producer, node_at(producer, "upstream_index"))
            .join(consumer, node_at(consumer, "downstream_index"))
            .outerjoin(
                dependencies,
                and_(
                    dependencies.c.upstream_id == producer.c.work_item_id,
                    dependencies.c.downstream_id == consumer.c.work_item_id,
                    dependencies.c.required_result == plan_edges.c.required_result,
                ),
            )
        )
        .where(
            plan_edges.c.objective_id == objective,
            plan_edges.c.input_revision == revision,
            plan_edges.c.dependency_id.is_(None),
            producer.c.work_item_id.is_not(None),
            consumer.c.work_item_id.is_not(None),
        )
    )
    if touched is not None:
        pairs = pairs.where(
            or_(plan_edges.c.upstream_index == touched, plan_edges.c.downstream_index == touched)
        )
    now = utc_now().isoformat()
    new_edges, bindings, restored = [], [], []
    for row in await connection.execute(pairs):
        identifier = row.existing or new_id("hdependency")
        if not row.existing:
            new_edges.append(
                dict(
                    id=identifier,
                    objective_id=objective,
                    upstream_id=row.upstream,
                    downstream_id=row.downstream,
                    required_result=row.required_result,
                    status="pending",
                    created_at=now,
                    updated_at=now,
                )
            )
        elif row.status == "superseded":
            restored.append({"link_id": identifier})
        bindings.append({"edge_key": row.id, "materialized": identifier})
    if new_edges:
        await connection.execute(insert(dependencies), new_edges)
    if restored:
        await connection.execute(
            update(dependencies)
            .where(dependencies.c.id == bindparam("link_id"), dependencies.c.result_ref.is_(None))
            .values(status="pending", version=dependencies.c.version + 1, updated_at=now),
            restored,
        )
    if bindings:
        await connection.execute(
            update(plan_edges)
            .where(plan_edges.c.id == bindparam("edge_key"))
            .values(dependency_id=bindparam("materialized")),
            bindings,
        )
    if touched is None:
        return
    pending_edge = (
        select(plan_edges.c.id)
        .where(
            plan_edges.c.objective_id == objective,
            plan_edges.c.input_revision == revision,
            plan_edges.c.dependency_id.is_(None),
            or_(plan_edges.c.upstream_index == touched, plan_edges.c.downstream_index == touched),
        )
        .limit(1)
    )
    if bindings or await connection.scalar(pending_edge):
        from zeekagent.modules.storage.internal.persistence.hyperagent import handoff_publication

        # Learning even one endpoint can rule out an ambiguous match for another pending delivery.
        await handoff_publication.attach_publications(connection, objective, revision)


def readiness_values(now: str) -> dict[str, ColumnElement[Any]]:
    prerequisite = unmet_prerequisite(plan_outcomes, plan_edges, work_items)
    return {
        "dispatch_state": case((prerequisite, "waiting_dependency"), else_="ready"),
        "ready_since": case((prerequisite, None), else_=now),
    }


async def refresh_readiness(
    connection: AsyncConnection, objective: str, revision: int, *, item: str | None = None
) -> None:
    node = (
        (plan_outcomes.c.objective_id == work_items.c.objective_id)
        & (plan_outcomes.c.input_revision == work_items.c.input_revision)
        & (plan_outcomes.c.requirement_id == work_items.c.goal_ref)
    )
    known = select(literal(1)).select_from(plan_outcomes).where(node).exists()
    now = utc_now().isoformat()
    values = readiness_values(now)
    change = (
        update(work_items)
        .where(
            work_items.c.objective_id == objective,
            work_items.c.input_revision == revision,
            work_items.c.dispatch_state.in_(QUEUE_STATES),
            work_items.c.session_id.is_(None),
            known,
            work_items.c.dispatch_state != values["dispatch_state"],
        )
        .values(
            **values,
            updated_at=now,
            version=work_items.c.version + 1,
        )
    )
    if item is not None:
        change = change.where(work_items.c.id == item)
    await connection.execute(change)


async def publish_edges(
    connection: AsyncConnection,
    objective: str,
    revision: int,
    requirement_ids: list[str],
    edges: list[HyperPlanDependency],
) -> bool:
    previous = await connection.scalar(
        select(func.max(plan_outcomes.c.input_revision)).where(
            plan_outcomes.c.objective_id == objective, plan_outcomes.c.input_revision < revision
        )
    )
    old_ids: set[str] = set()
    old_edges: set[tuple[str, str, str]] = set()
    if previous is not None:
        old_ids = set(
            await connection.scalars(
                select(plan_outcomes.c.requirement_id).where(
                    plan_outcomes.c.objective_id == objective,
                    plan_outcomes.c.input_revision == previous,
                )
            )
        )
        upstream, downstream = plan_outcomes.alias("up"), plan_outcomes.alias("down")
        rows = await connection.execute(
            select(
                upstream.c.requirement_id, downstream.c.requirement_id, plan_edges.c.required_result
            )
            .select_from(
                plan_edges.join(upstream, node_at(upstream, "upstream_index")).join(
                    downstream, node_at(downstream, "downstream_index")
                )
            )
            .where(plan_edges.c.objective_id == objective, plan_edges.c.input_revision == previous)
        )
        old_edges = {(a, b, c) for a, b, c in rows}
    if edges:
        await connection.execute(
            insert(plan_edges),
            [
                dict(
                    id=new_id("hplanedge"),
                    objective_id=objective,
                    input_revision=revision,
                    upstream_index=e.upstream_index,
                    downstream_index=e.downstream_index,
                    required_result=e.required_result.strip(),
                )
                for e in edges
            ],
        )
        await bind_dependencies(connection, objective, revision)
    if old_edges:
        materialized = select(plan_edges.c.dependency_id).where(
            plan_edges.c.objective_id == objective, plan_edges.c.dependency_id.is_not(None)
        )
        unstarted = select(work_items.c.id).where(
            work_items.c.objective_id == objective,
            work_items.c.session_id.is_(None),
            work_items.c.dispatch_state.in_(UNSTARTED),
        )
        await connection.execute(
            update(dependencies)
            .where(
                dependencies.c.id.in_(materialized.where(plan_edges.c.input_revision == previous)),
                dependencies.c.id.not_in(
                    materialized.where(plan_edges.c.input_revision == revision)
                ),
                dependencies.c.downstream_id.in_(unstarted),
                dependencies.c.status == "pending",
                dependencies.c.result_ref.is_(None),
            )
            .values(
                status="superseded",
                version=dependencies.c.version + 1,
                updated_at=utc_now().isoformat(),
            )
        )
    await refresh_readiness(connection, objective, revision)
    current_edges = {
        (
            requirement_ids[e.upstream_index],
            requirement_ids[e.downstream_index],
            e.required_result.strip(),
        )
        for e in edges
    }
    return old_ids != set(requirement_ids) or old_edges != current_edges
