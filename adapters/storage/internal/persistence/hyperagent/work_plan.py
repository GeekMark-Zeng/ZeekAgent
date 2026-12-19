"""Versioned delivery requirements and prerequisite edges, including as-yet unassigned outcomes."""

from collections import defaultdict, deque
from functools import lru_cache
from typing import Any

from sqlalchemy import (
    JSON,
    Integer,
    Select,
    String,
    and_,
    bindparam,
    case,
    func,
    insert,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, FromClause, Update

from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.placement_rows import (
    PLACEMENT_BATCH,
    requirement_values,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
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
from zeekagent.domain.hyper_planning import HyperPlanDependency
from zeekagent.domain.hyper_targets import HyperTargetResolution
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.serialization import new_id, utc_now

QUEUE_STATES = ("registered", "ready", "waiting_dependency")
DEFERRED = "optional_deferred"
UNSTARTED = (*QUEUE_STATES, DEFERRED)
START_DEFERRED = "start_deferred_work"
REQUIREMENT_PAGE = 32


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


@lru_cache(maxsize=2)
def reusable_queries(has_settings: bool) -> tuple[Select[tuple[Any, ...]], Select[tuple[Any, ...]]]:
    objective = bindparam("current_goal", type_=String)
    revision = bindparam("current_revision", type_=Integer)
    r, w, u = requirements.c, work_items.c, inputs.c
    available = (
        ~select(plan_outcomes.c.requirement_id)
        .where(
            plan_outcomes.c.objective_id == objective,
            plan_outcomes.c.input_revision == revision,
            plan_outcomes.c.requirement_id == r.id,
        )
        .correlate(requirements)
        .exists()
    )
    names = func.json_each(bindparam("matching_outcomes", type_=JSON)).table_valued("value")
    matching = select(r.id, r.expected_outcome).where(
        r.objective_id == objective, r.expected_outcome.in_(select(names.c.value)), available
    )
    same_settings = (
        u.execution_settings == bindparam("source_settings", type_=JSON)
        if has_settings
        else or_(
            u.execution_settings.is_(None),
            u.execution_settings == JSON.NULL,
            u.execution_settings == {},
        )
    )
    owned = (
        matching.add_columns(w.id, w.workspace_id)
        .join(work_items, w.id == r.owner_item_id)
        .join(inputs, (u.id == r.source_input_id) & (u.objective_id == r.objective_id))
        .where(
            w.input_revision < revision,
            w.intent == "active",
            w.management_state == "managed",
            w.session_id.is_(None),
            w.dispatch_state.in_(UNSTARTED),
            same_settings,
            ~select(target_resolutions.c.id)
            .where(
                target_resolutions.c.objective_id == w.objective_id,
                target_resolutions.c.work_item_id == w.id,
                target_resolutions.c.input_revision == w.input_revision,
                target_resolutions.c.basis == "existing_session",
            )
            .exists(),
            ~select(transitions.c.id).where(transitions.c.id == "adopt:" + w.id).exists(),
        )
        .order_by(w.input_revision.desc(), w.id)
    )
    old = plan_outcomes.alias("previous_node")
    t = target_resolutions.c
    unassigned = (
        matching.add_columns(t.workspace_reference)
        .join(old, old.c.requirement_id == r.id)
        .join(
            target_resolutions,
            (t.objective_id == old.c.objective_id)
            & (t.input_revision == old.c.input_revision)
            & (t.proposal_index == old.c.proposal_index),
        )
        .where(
            r.owner_item_id.is_(None),
            old.c.input_revision < revision,
        )
        .order_by(old.c.input_revision.desc(), old.c.proposal_index)
    )
    return owned, unassigned


type OutcomeGroups = dict[str | None, dict[str, str | deque[str]]]


def remember_requirement(
    groups: OutcomeGroups, scope: str | None, outcome: str, requirement: str
) -> None:
    # Most outcomes are unique. Allocate an ordered queue only for genuine alternatives.
    named = groups.setdefault(scope, {})
    current = named.get(outcome)
    if current is None:
        named[outcome] = requirement
    elif isinstance(current, str):
        named[outcome] = deque((current, requirement))
    else:
        current.append(requirement)


class AvailableRequirements:
    """Reserve each eligible old responsibility at most once while building the new plan."""

    def __init__(self) -> None:
        self.used: set[str] = set()
        self.assigned_items: set[str] = set()
        self.owned: OutcomeGroups = {}
        self.item_for: dict[str, str] = {}
        self.by_item: dict[tuple[str, str, str], list[str]] = defaultdict(list)
        self.unassigned: OutcomeGroups = {}

    @classmethod
    async def load(
        cls,
        connection: AsyncConnection,
        objective: str,
        revision: int,
        settings: dict[str, object],
        outcomes: set[str],
        bound_items: set[str] | None = None,
    ) -> "AvailableRequirements":
        result = cls()
        if revision == 1:
            return result
        owned, unassigned = reusable_queries(bool(settings))
        params = {
            "current_goal": objective,
            "current_revision": revision,
            "matching_outcomes": sorted(outcomes),
            "source_settings": settings,
        }
        async with connection.stream(owned, params) as rows:
            async for page in rows.partitions(REQUIREMENT_PAGE):
                for requirement, outcome, item, workspace in page:
                    remember_requirement(result.owned, workspace, outcome, requirement)
                    result.item_for[requirement] = item
                    if bound_items and item in bound_items:
                        result.by_item[outcome, workspace, item].append(requirement)
        async with connection.stream(unassigned, params) as rows:
            async for page in rows.partitions(REQUIREMENT_PAGE):
                for requirement, outcome, reference in page:
                    remember_requirement(result.unassigned, reference, outcome, requirement)
        return result

    def record(self, requirement: str, item: str | None) -> None:
        self.used.add(requirement)
        if item:
            self.assigned_items.add(item)

    def next_for(
        self, groups: OutcomeGroups, scope: str | None, outcome: str
    ) -> tuple[str, str | None] | None:
        named = groups.get(scope)
        while named and (current := named.get(outcome)) is not None:
            if isinstance(current, str):
                requirement = current
                del named[outcome]
            else:
                requirement = current.popleft()
                if not current:
                    del named[outcome]
            item = self.item_for.get(requirement)
            if requirement not in self.used and (item is None or item not in self.assigned_items):
                return requirement, item
        return None

    def take(
        self,
        outcome: str,
        reference: str | None,
        workspace: HyperWorkspaceSummary | None,
        bound_item: str | None,
    ) -> tuple[str, str | None] | None:
        if bound_item is not None:
            if workspace and bound_item not in self.assigned_items:
                for requirement in self.by_item.get((outcome, workspace.id, bound_item), ()):
                    if requirement not in self.used:
                        return requirement, bound_item
            return None
        if workspace and (owned := self.next_for(self.owned, workspace.id, outcome)):
            return owned
        return self.next_for(self.unassigned, reference, outcome)


async def requirement_for(
    connection: AsyncConnection,
    row: HyperTargetResolution,
    workspace: HyperWorkspaceSummary | None,
    settings: dict[str, object],
) -> tuple[str, str | None]:
    available = await AvailableRequirements.load(
        connection, row.objective_id, row.input_revision, settings, {row.outcome}
    )
    return available.take(row.outcome, row.workspace_reference, workspace, None) or (
        await create_requirement(connection, row),
        None,
    )


async def create_requirement(connection: AsyncConnection, row: HyperTargetResolution) -> str:
    identifier = new_id("requirement")
    await connection.execute(
        insert(requirements), requirement_values(row, identifier, utc_now().isoformat())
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
        from zeekagent.adapters.storage.internal.persistence.hyperagent import handoff_publication

        # Learning even one endpoint can rule out an ambiguous match for another pending delivery.
        await handoff_publication.attach_publications(connection, objective, revision)


def readiness_values(
    now: str | ColumnElement[str], *, blocked: ColumnElement[bool] | None = None
) -> dict[str, ColumnElement[Any]]:
    if blocked is None:
        blocked = unmet_prerequisite(plan_outcomes, plan_edges, work_items)
    return {
        "dispatch_state": case((blocked, "waiting_dependency"), else_="ready"),
        "ready_since": case((blocked, None), else_=now),
    }


@lru_cache(maxsize=2)
def readiness_update(subset: bool) -> Update:
    node = (
        (plan_outcomes.c.objective_id == work_items.c.objective_id)
        & (plan_outcomes.c.input_revision == work_items.c.input_revision)
        & (plan_outcomes.c.requirement_id == work_items.c.goal_ref)
    )
    known = select(literal(1)).select_from(plan_outcomes).where(node).exists()
    now = bindparam("ready_at", type_=String)
    # Evaluate the full grant chain once for every eligible item in this statement.
    # The filter, next state and ready timestamp all use that same observation.
    checks = select(
        work_items.c.id,
        unmet_prerequisite(plan_outcomes, plan_edges, work_items).label("blocked"),
    ).where(
        work_items.c.objective_id == bindparam("ready_goal"),
        work_items.c.input_revision == bindparam("ready_revision"),
        work_items.c.dispatch_state.in_(QUEUE_STATES),
        work_items.c.session_id.is_(None),
        known,
    )
    if subset:
        checks = checks.where(work_items.c.id.in_(bindparam("ready_items", expanding=True)))
    checked = checks.cte("queue_eligibility").prefix_with("MATERIALIZED")
    values = readiness_values(now, blocked=checked.c.blocked)
    return (
        update(work_items)
        .where(
            work_items.c.id == checked.c.id,
            work_items.c.dispatch_state != values["dispatch_state"],
        )
        .values(
            **values,
            updated_at=now,
            version=work_items.c.version + 1,
        )
    )


async def refresh_readiness(
    connection: AsyncConnection, objective: str, revision: int, *, items: list[str] | None = None
) -> None:
    params: dict[str, object] = dict(
        ready_goal=objective, ready_revision=revision, ready_at=utc_now().isoformat()
    )
    if items is not None:
        if not items:
            return
        params["ready_items"] = items
    await connection.execute(readiness_update(items is not None), params)


async def publish_edges(
    connection: AsyncConnection,
    objective: str,
    revision: int,
    requirement_ids: list[str],
    edges: list[HyperPlanDependency],
    *,
    pending_items: list[str] | None = None,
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
    # New roots were inserted ready. Check their dependents together, after binding all edges.
    if pending_items is not None and len(pending_items) >= PLACEMENT_BATCH:
        pending_items = None
    await refresh_readiness(connection, objective, revision, items=pending_items)
    current_edges = {
        (
            requirement_ids[e.upstream_index],
            requirement_ids[e.downstream_index],
            e.required_result.strip(),
        )
        for e in edges
    }
    return old_ids != set(requirement_ids) or old_edges != current_edges
