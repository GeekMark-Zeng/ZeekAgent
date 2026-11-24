"""Persist the ordinary task identity seen at input and the placement that may use it."""

from collections import defaultdict
from typing import Any

from sqlalchemy import and_, case, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, Select

from zeekagent.domain.hyper_native_reference import (
    NativeRecipients,
    NativeReference,
    PendingNativeChoice,
    addressed_owners,
)
from zeekagent.domain.hyper_planning import HyperPlan
from zeekagent.domain.hyper_targets import HyperTargetResolution
from zeekagent.modules.contracts.api.target_selection import TargetSelection
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    plan_outcomes,
    requirements,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.work_plan import UNSTARTED

INPUT = "pin_native_reference"
TARGET = "bind_native_reference"
ADOPTION_ACTION = "adopt_development"
ADOPTION_PREFIX = "adopt:"


def input_key(source: str, reference: str) -> str:
    return "native_input:" + source + ":" + reference


async def record_input(
    conn: AsyncConnection,
    pins: dict[str, NativeReference],
    objective: str,
    source: str,
    revision: int,
    version: int,
    epoch: str,
    now: str,
) -> None:
    await conn.execute(
        insert(transitions),
        [
            dict(
                id=input_key(source, pin.reference),
                objective_id=objective,
                scope_kind="input",
                scope_id=source,
                cause_ref=pin.reference,
                action=INPUT,
                input_revision=revision,
                expected_version=version,
                database_epoch=epoch,
                status="accepted",
                coordinator_binding_snapshot=pin.model_dump(mode="json"),
                created_at=now,
                updated_at=now,
            )
            for pin in pins.values()
        ],
    )


async def for_input(conn: AsyncConnection, source: str) -> dict[str, NativeReference]:
    t = transitions.c
    rows = await conn.execute(
        select(t.cause_ref, t.coordinator_binding_snapshot).where(
            t.scope_kind == "input", t.scope_id == source, t.action == INPUT
        )
    )
    return {ref: NativeReference.model_validate(snapshot) for ref, snapshot in rows}


async def for_reference(
    conn: AsyncConnection, source: str, reference: str
) -> NativeReference | None:
    t = transitions.c
    saved = await conn.scalar(
        select(t.coordinator_binding_snapshot).where(
            t.id == input_key(source, reference), t.action == INPUT
        )
    )
    return NativeReference.model_validate(saved) if saved else None


async def bind(
    conn: AsyncConnection, row: HyperTargetResolution, pin_id: str, epoch: str, now: str
) -> None:
    await conn.execute(
        insert(transitions).values(
            id="native_target:" + row.id,
            objective_id=row.objective_id,
            scope_kind="target",
            scope_id=row.id,
            cause_ref=pin_id,
            action=TARGET,
            status="accepted",
            input_revision=row.input_revision,
            expected_version=row.version,
            database_epoch=epoch,
            created_at=now,
            updated_at=now,
        )
    )


def target_binding() -> Select[tuple[Any, ...]]:
    pin = transitions.alias("original_native_input")
    link = transitions.c
    return (
        select(
            pin.c.id,
            pin.c.coordinator_binding_snapshot,
            pin.c.cause_ref.label("original_ref"),
            pin.c.scope_id.label("source_id"),
        )
        .select_from(transitions.join(pin, pin.c.id == link.cause_ref))
        .where(
            link.action == TARGET, pin.c.action == INPUT, pin.c.objective_id == link.objective_id
        )
    )


def original_reference() -> ColumnElement[str]:
    binding = target_binding()
    return (
        binding.with_only_columns(binding.selected_columns.original_ref)
        .where(transitions.c.id == "native_target:" + target_resolutions.c.id)
        .correlate(target_resolutions)
        .scalar_subquery()
    )


async def for_target(conn: AsyncConnection, target: str) -> NativeReference | None:
    row = (
        await conn.execute(target_binding().where(transitions.c.id == "native_target:" + target))
    ).first()
    return NativeReference.model_validate(row[1]) if row else None


async def owns_passage(
    conn: AsyncConnection,
    objective: str,
    revision: int,
    index: int,
    origin: str,
    explicit: NativeReference,
) -> bool:
    """A refined choice may carry original words only along the very same delivery requirement."""
    n, t = plan_outcomes.c, target_resolutions.c
    current = plan_outcomes.alias("receiving_node")
    requirement = (
        select(current.c.requirement_id)
        .where(
            current.c.objective_id == objective,
            current.c.input_revision == revision,
            current.c.proposal_index == index,
        )
        .scalar_subquery()
    )
    binding = target_binding()
    proof = binding.selected_columns.coordinator_binding_snapshot
    owned = (
        binding.join(target_resolutions, transitions.c.id == "native_target:" + t.id)
        .join(
            plan_outcomes,
            (n.objective_id == t.objective_id)
            & (n.input_revision == t.input_revision)
            & (n.proposal_index == t.proposal_index),
        )
        .where(
            t.source_input_id == origin,
            n.objective_id == objective,
            n.requirement_id == requirement,
            proof["session_id"].as_string() == explicit.session_id,
            proof["run_id"].as_string() == explicit.run_id,
            proof["new_session_task"]["binding_digest"].as_string()
            == (explicit.new_session_task.binding_digest if explicit.new_session_task else None),
        )
    )
    return bool(await conn.scalar(select(owned.exists())))


async def keep_pending(
    conn: AsyncConnection,
    objective: str,
    plan: HyperPlan,
    native: NativeRecipients,
    policy: TargetSelection,
) -> bool:
    t, n, r, w = target_resolutions.c, plan_outcomes.c, requirements.c, work_items.c
    binding = target_binding()
    rows = await conn.execute(
        binding.add_columns(
            n.requirement_id,
            r.expected_outcome,
            r.owner_item_id,
            inputs.c.input_revision,
            case((t.basis == "existing_session", inputs.c.text)).label("original"),
        )
        .join(target_resolutions, transitions.c.id == "native_target:" + t.id)
        .join(
            plan_outcomes,
            (n.objective_id == t.objective_id)
            & (n.input_revision == t.input_revision)
            & (n.proposal_index == t.proposal_index),
        )
        .join(requirements, (r.id == n.requirement_id) & (r.objective_id == n.objective_id))
        .join(inputs, inputs.c.id == binding.selected_columns.source_id)
        .outerjoin(work_items, w.id == r.owner_item_id)
        .where(
            n.objective_id == objective,
            or_(
                r.owner_item_id.is_(None),
                and_(
                    t.basis == "existing_session",
                    t.work_item_id == w.id,
                    w.input_revision == n.input_revision,
                    w.session_id.is_(None),
                    w.intent == "active",
                    w.management_state == "managed",
                    w.dispatch_state.in_(UNSTARTED),
                ),
            ),
        )
        .order_by(n.input_revision.desc())
    )
    by_index: dict[int, list[PendingNativeChoice]] = defaultdict(list)
    by_outcome: dict[str, list[PendingNativeChoice]] = defaultdict(list)
    required: set[str] = set()
    claims = defaultdict(list)
    for claim in plan.source_assignments or []:
        claims[claim.input_revision].append(claim)
    owners_by_source: dict[int, dict[str, set[int]]] = {}
    seen: set[str] = set()
    for capture, data, _, _, requirement, outcome, owner, revision, original in rows:
        if requirement in seen:
            continue
        seen.add(requirement)
        choice = PendingNativeChoice(
            requirement, capture, NativeReference.model_validate(data), owner
        )
        if owner:
            required.add(requirement)
            if claims[revision] and revision not in owners_by_source:
                owners = defaultdict(set)
                for _, _, ref, assigned_owners in addressed_owners(original, claims[revision]):
                    owners[ref].update(assigned_owners)
                owners_by_source[revision] = owners
            indices = owners_by_source.get(revision, {}).get(choice.pin.reference, set())
            if len(indices) > 1:
                return False
            if indices:
                by_index[next(iter(indices))].append(choice)
                continue
        by_outcome[outcome].append(choice)
    assigned: set[str] = set()
    for index, proposal in enumerate(plan.proposals):
        reference = (proposal.workspace_reference or "").strip()
        explicit = native.by_index.get(index)
        matching = []
        for choice in [*by_index[index], *by_outcome[proposal.outcome]]:
            pin = choice.pin
            if explicit:
                if (
                    bool(pin.new_session_task) != bool(explicit.new_session_task)
                    or pin.session_id != explicit.session_id
                    or (
                        not pin.reference.startswith("session_")
                        and pin.development_id != explicit.development_id
                    )
                ):
                    continue
            elif (
                reference
                and reference != pin.reference
                and not policy.exact(reference, [pin.workspace])
            ):
                continue
            matching.append(choice)
        if matching:
            choice = matching[0]
            if len(matching) != 1 or choice.requirement in assigned:
                return False
            assigned.add(choice.requirement)
            native.pending[index] = choice
    return required <= assigned
