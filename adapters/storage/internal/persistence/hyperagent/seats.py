"""A reservation and its accepted Run occupy one managed place, including unfinished effects."""

from typing import Literal

from sqlalchemy import and_, false, func, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.agent_task_lease_tables import (
    agent_task_leases,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_tables import (
    agent_tasks,
    executing_run_id,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    task_requires_review,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import MODEL_SETTING
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    objectives,
    plan_edges,
    plan_outcomes,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.run_queue import ClaimClass, ClaimGate
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.hyper_objectives import HyperExecutionCapacity

_unsettled_owners = union_all(
    select(executing_run_id)
    .join(agent_task_leases, agent_task_leases.c.task_id == agent_tasks.c.id)
    .where(agent_task_leases.c.owner.is_not(None), executing_run_id.is_not(None)),
    select(operations.c.run_id).where(
        operations.c.run_id.is_not(None),
        operations.c.status.in_(("running", "unknown")),
    ),
    select(processes.c.run_id).where(
        processes.c.run_id.is_not(None),
        processes.c.status.in_(("starting", "running", "stopping", "recovery_required")),
    ),
)
# Inside a task-list CASE, a correlated EXISTS rescans all historical effects for every row.
unsettled_work = runs.c.id.in_(_unsettled_owners)
occupies_seat = or_(runs.c.status.in_(("queued", "running", "cancelling")), unsettled_work)
_initial_reservation = (
    select(assignments.c.id)
    .select_from(
        assignments.join(work_items, work_items.c.id == assignments.c.work_item_id).join(
            objectives, objectives.c.id == work_items.c.objective_id
        )
    )
    .where(
        assignments.c.run_id == runs.c.id,
        assignments.c.generation == runs.c.generation,
        assignments.c.status == "active",
        ~assignments.c.dispatch_key.startswith("execution:"),
        work_items.c.intent == "active",
        objectives.c.intent == "active",
        assignments.c.control_epoch == objectives.c.control_epoch,
        ~select(transitions.c.id)
        .where(
            transitions.c.scope_kind == "run",
            transitions.c.scope_id == runs.c.id,
            transitions.c.action == "release_dispatch_slot",
        )
        .correlate(runs)
        .exists(),
    )
    .correlate(runs)
    .exists()
)
# Initial dispatch already reserved a place. A user retry enters the native queue without
# a reservation and competes for a place when claimed. Both still block final delivery.
_executing = or_(runs.c.status.in_(("running", "cancelling")), unsettled_work)
_holds_place = or_(
    _executing,
    and_(
        runs.c.status == "queued",
        runs.c.snapshot_json["retry_of_run_id"].as_string().is_(None),
        runs.c.snapshot_json["origin_run_id"].as_string().is_(None),
        _initial_reservation,
    ),
)
has_assignment = (
    select(assignments.c.id)
    .where(
        assignments.c.run_id == runs.c.id,
        assignments.c.generation == runs.c.generation,
        assignments.c.status == "active",
    )
    .exists()
)
_reserved = (
    select(func.count())
    .select_from(transitions)
    .where(
        transitions.c.action == "dispatch",
        transitions.c.status == "leased",
    )
    .scalar_subquery()
)
_managed_places = (
    select(func.count())
    .select_from(assignments.join(runs, runs.c.id == assignments.c.run_id))
    .where(
        assignments.c.status == "active",
        assignments.c.generation == runs.c.generation,
        _holds_place,
    )
)
_managed = _managed_places.scalar_subquery()
_foreground = (
    select(func.count())
    .select_from(runs)
    .where(
        runs.c.status.in_(("running", "cancelling")),
        runs.c.worker_owner.is_not(None),
        ~has_assignment,
    )
    .correlate(None)
    .scalar_subquery()
)
_count = select(_reserved + _managed, _foreground)
_breakdown = _managed_places.with_only_columns(
    func.count().label("bound"),
    func.count().filter(_executing).label("executing"),
    _reserved.label("preparing"),
    _foreground.label("ordinary"),
)


async def seats(connection: AsyncConnection) -> tuple[int, int]:
    managed, foreground = (await connection.execute(_count)).one()
    return managed, foreground


async def execution_capacity(
    connection: AsyncConnection, service_limit: int, configured: int
) -> HyperExecutionCapacity:
    bound, executing, preparing, ordinary = (await connection.execute(_breakdown)).one()
    managed = preparing + bound
    limit = min(configured, service_limit)
    return HyperExecutionCapacity(
        service_limit=service_limit,
        managed_limit=limit,
        foreground_active=ordinary,
        managed_executing=executing,
        managed_reserved=managed - executing,
        available=max(0, min(limit - managed, service_limit - ordinary - managed)),
    )


_linked = (
    select(assignments.c.id)
    .where(
        assignments.c.run_id == runs.c.id,
        assignments.c.status.in_(("active", "review_required")),
    )
    .exists()
)
_current = (
    select(assignments.c.id)
    .select_from(
        assignments.join(work_items, work_items.c.id == assignments.c.work_item_id).join(
            objectives, objectives.c.id == work_items.c.objective_id
        )
    )
    .where(
        assignments.c.run_id == runs.c.id,
        assignments.c.status == "active",
        assignments.c.generation == runs.c.generation,
        objectives.c.intent != "stopped",
        ~task_requires_review(),
        work_items.c.intent != "stopped",
        work_items.c.management_state == "managed",
        or_(
            runs.c.status != "queued",
            and_(work_items.c.intent == "active", objectives.c.intent == "active"),
        ),
        ~unmet_prerequisite(plan_outcomes, plan_edges, work_items),
        ~stale_execution_input(),
        ~and_(
            work_items.c.dispatch_state == "awaiting_revalidation",
            runs.c.status == "queued",
            runs.c.snapshot_json["retry_of_run_id"].as_string().is_not(None),
            select(transitions.c.id)
            .where(
                transitions.c.scope_kind == "work_item",
                transitions.c.scope_id == work_items.c.id,
                transitions.c.action == "revalidate_delivery",
                transitions.c.input_revision == work_items.c.input_revision,
                transitions.c.status.in_(("held", "pending")),
                transitions.c.cause_ref.startswith("dependency-review:"),
            )
            .correlate(work_items)
            .exists(),
        ),
    )
    .correlate(runs)
    .exists()
)
_window = (
    select(service_meta.c.value_json["max_active_work_items"].as_integer())
    .where(service_meta.c.key == MODEL_SETTING)
    .scalar_subquery()
)
needs_resume_slot = and_(_current, ~_holds_place)
_policy = select(
    _window,
    select(assignments.c.id)
    .where(assignments.c.status.in_(("active", "review_required")))
    .exists(),
)


async def claim_filter(
    connection: AsyncConnection, kind: Literal["any", "foreground", "managed"], shared_limit: int
) -> ColumnElement[bool] | None:
    window, has_managed = (await connection.execute(_policy)).one()
    if window is None and not has_managed:
        return false() if kind == "managed" else None
    occupied, foreground = await seats(connection)
    new_slot = occupied + foreground < shared_limit
    ordinary = ~_linked if new_slot else false()
    if kind == "foreground":
        return ordinary
    retained = _current if new_slot and occupied < (window or 5) else and_(_current, _holds_place)
    return retained if kind == "managed" else or_(ordinary, retained)


def managed_claim_gate(database: Database, capacity: int) -> ClaimGate:
    async def current(connection: AsyncConnection, kind: ClaimClass) -> ColumnElement[bool] | None:
        if not database.may_have_managed_work:
            return false() if kind == "managed" else None
        return await claim_filter(connection, kind, capacity)

    return current
