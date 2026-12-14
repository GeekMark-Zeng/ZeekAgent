"""Resolve the model routes shared by all original inputs that contributed to a plan."""

from collections.abc import Mapping

from pydantic import JsonValue
from sqlalchemy import JSON, and_, bindparam, case, func, insert, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, FromClause

from zeekagent.domain.harness import HarnessMode
from zeekagent.domain.hyper_inquiries import NON_PLANNING_STATES
from zeekagent.domain.verification_policy import VerificationStrategy
from zeekagent.modules.contracts.api.coordinator_models import CoordinationIndexRoute
from zeekagent.modules.contracts.api.permissions import PermissionLevel
from zeekagent.modules.storage.internal.persistence.hyperagent import plan_extensions
from zeekagent.modules.storage.internal.persistence.hyperagent.plan_membership import (
    source_grant_for,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    input_verification_strategy,
    inputs,
    mandates,
    target_resolutions,
    transitions,
)


async def issue_source_mandate(
    conn: AsyncConnection,
    objective: str,
    source: str,
    *,
    routes: dict[str, str],
    permission: PermissionLevel,
    control_epoch: int,
    now: str,
    task: str | None = None,
    strategy: VerificationStrategy | None = None,
    receiver_settings: bool = False,
) -> None:
    refs: list[JsonValue] = [source, task] if task is not None else [source]
    if receiver_settings:
        refs.append({"kind": "receiver_directives"})
    await conn.execute(
        insert(mandates).values(
            id="mandate:" + source,
            objective_id=objective,
            work_item_id=task,
            issuer_ref=source,
            scope_refs=refs,
            allowed_model_routes=routes,
            permission_ceiling=permission,
            verification_strategy=strategy or "inherit",
            revocation_epoch=control_epoch,
            status="active",
            created_at=now,
            updated_at=now,
        )
    )


async def objective_harness(
    conn: AsyncConnection, objective: str, epoch: str, revision: int
) -> HarnessMode | None:
    """Only the original new-goal draft can pin a mode across placement revisions."""
    return await conn.scalar(
        select(inputs.c.execution_settings["harness_mode"].as_string())
        .where(
            inputs.c.objective_id == objective,
            inputs.c.request_epoch == epoch,
            inputs.c.issuer_kind == "user",
            inputs.c.work_item_id.is_(None),
            inputs.c.delivery_state.not_in(("addressed", *NON_PLANNING_STATES)),
            inputs.c.input_revision.between(restore_input_floor(objective), revision),
        )
        .order_by(inputs.c.input_revision)
        .limit(1)
    )


async def latest_verification_choice(
    conn: AsyncConnection, objective: str, epoch: str, revision: int
) -> VerificationStrategy | None:
    """Only explicit user choices in the current planning history apply to future new tasks."""
    return await conn.scalar(
        select(input_verification_strategy)
        .where(
            inputs.c.objective_id == objective,
            inputs.c.request_epoch == epoch,
            inputs.c.issuer_kind == "user",
            inputs.c.work_item_id.is_(None),
            inputs.c.delivery_state.not_in(("addressed", *NON_PLANNING_STATES)),
            inputs.c.input_revision.between(restore_input_floor(objective), revision),
            input_verification_strategy.is_not(None),
        )
        .order_by(inputs.c.input_revision.desc())
        .limit(1)
    )


_origin = inputs.alias("dispatch_input")
_issued = mandates.alias("dispatch_mandate")


active_source_mandate = source_grant_for(inputs, mandates)
_contributing_routes = (
    select(mandates.c.allowed_model_routes)
    .select_from(
        _issued.join(
            _origin,
            and_(
                _origin.c.id == _issued.c.issuer_ref,
                _origin.c.objective_id == _issued.c.objective_id,
            ),
        )
        .join(
            inputs,
            and_(
                inputs.c.objective_id == _origin.c.objective_id,
                inputs.c.input_revision <= _origin.c.input_revision,
                inputs.c.request_epoch == _origin.c.request_epoch,
                # A task-specific recovery instruction authorizes only its own user message.
                or_(
                    inputs.c.id == _origin.c.id,
                    _origin.c.work_item_id.is_(None) & inputs.c.work_item_id.is_(None),
                ),
                inputs.c.input_revision >= restore_input_floor(_origin.c.objective_id),
                inputs.c.issuer_kind == "user",
                or_(
                    (_origin.c.delivery_state != "addressed")
                    & inputs.c.delivery_state.not_in(("addressed", *NON_PLANNING_STATES)),
                    (inputs.c.id == _origin.c.id)
                    & plan_extensions.extension_plan(_origin).is_not(None),
                ),
            ),
        )
        .outerjoin(mandates, active_source_mandate)
    )
    .where(
        _issued.c.id == bindparam("mandate"),
        _issued.c.id == "mandate:" + _origin.c.id,
        _origin.c.issuer_kind == "user",
    )
)


def active_input_mandate(command: FromClause) -> ColumnElement[bool]:
    c, m = command.c, mandates.c
    return and_(
        m.id == "mandate:" + c.id,
        m.objective_id == c.objective_id,
        m.work_item_id == c.work_item_id,
        m.issuer_ref == c.parent_input_id,
        m.version == c.mandate_revision,
        m.revocation_epoch == c.control_epoch,
        m.status == "active",
    )


def private_to_original_recipient(
    source_id: ColumnElement[str], placement_source: str | ColumnElement[str]
) -> ColumnElement[bool]:
    """An addressed message reaches its named work item through its own delivery grant."""
    original = inputs.alias("addressed_origin")
    return (source_id != placement_source) & (
        select(original.c.id)
        .where(
            original.c.id == source_id,
            original.c.issuer_kind == "user",
            original.c.delivery_state == "addressed",
        )
        .correlate_except(original)
        .exists()
    )


def direct_command(command: FromClause) -> ColumnElement[bool]:
    c = command.c
    return (c.issuer_kind == "coordinator") & (
        c.client_request_id == "deliver:" + c.parent_input_id + ":" + c.work_item_id
    )


_command = inputs.alias("received_command")
_parent_grant = mandates.alias("received_plan_authority")
_no_parent = literal(None, type_=JSON(none_as_null=True))
_from_planning = (inputs.c.delivery_state != "addressed") | plan_extensions.extension_plan(
    inputs
).is_not(None)
_received_routes = (
    select(
        mandates.c.allowed_model_routes,
        case(
            (
                _from_planning,
                func.coalesce(_parent_grant.c.allowed_model_routes, literal({}, type_=JSON)),
            ),
            else_=_no_parent,
        ),
    )
    .select_from(
        transitions.join(_command, _command.c.id == transitions.c.cause_ref)
        .join(inputs, inputs.c.id == _command.c.parent_input_id)
        .outerjoin(mandates, active_input_mandate(_command))
        .outerjoin(_parent_grant, source_grant_for(inputs, _parent_grant))
    )
    .where(
        transitions.c.scope_kind == "work_item",
        transitions.c.scope_id == bindparam("item"),
        transitions.c.action == "deliver_input",
        transitions.c.status == "delivered",
        _command.c.work_item_id == transitions.c.scope_id,
        inputs.c.issuer_kind == "user",
        inputs.c.objective_id == transitions.c.objective_id,
        _contributing_routes.correlate(None).exists(),
    )
)


def restrict_routes(prior: dict[str, str] | None, allowed: Mapping[str, str]) -> dict[str, str]:
    if prior is None:
        return dict(allowed)
    return {key: value for key, value in prior.items() if allowed.get(key) == value}


async def source_model_routes(
    connection: AsyncConnection, mandate: str, *, work_item: str | None = None
) -> dict[str, str]:
    roots = _contributing_routes.add_columns(_no_parent)
    sources = union_all(roots, _received_routes) if work_item else roots
    entries = await connection.execute(sources, {"mandate": mandate, "item": work_item})
    # A standalone addressed message has one per-recipient grant. An excerpt of a
    # planning input must also respect the original user's current route grant.
    common: dict[str, str] | None = None
    for child, parent in entries:
        common = restrict_routes(common, child or {})
        if parent is not None:
            common = restrict_routes(common, parent)
        if not common:
            return {}
    return common or {}


async def permits_report_index(
    conn: AsyncConnection, goal: str, revision: int, task: str, grant: CoordinationIndexRoute
) -> bool:
    """Every contributing instruction must allow indexing, including material delivered later."""
    t, u = transitions.c, inputs.c
    snapshot = t.coordinator_binding_snapshot
    original = (
        select(snapshot)
        .select_from(
            inputs.outerjoin(
                transitions,
                and_(
                    t.cause_ref == u.id,
                    t.objective_id == u.objective_id,
                    t.action == "coordinate_input",
                    t.input_revision == u.input_revision,
                ),
            )
        )
        .where(
            u.objective_id == goal,
            u.input_revision <= revision,
            u.input_revision >= restore_input_floor(goal),
            u.issuer_kind == "user",
            u.delivery_state.not_in(("addressed", *NON_PLANNING_STATES)),
        )
    )
    received = select(snapshot).where(
        t.objective_id == goal,
        t.scope_kind == "work_item",
        t.scope_id == task,
        t.action == "deliver_input",
        t.status == "delivered",
    )
    placement = target_resolutions.c
    addition = (
        select(snapshot)
        .select_from(
            target_resolutions.join(inputs, u.id == placement.source_input_id).outerjoin(
                transitions,
                plan_extensions.accepted_extension(transitions, inputs)
                & (t.input_revision == placement.input_revision),
            )
        )
        .where(
            placement.work_item_id == task,
            placement.objective_id == goal,
            placement.input_revision == revision,
            u.delivery_state == "addressed",
        )
    )
    expected = grant.model_dump(mode="json")
    rows = (await conn.scalars(union_all(original, addition, received))).all()
    return bool(rows) and all((value or {}).get("index_route") == expected for value in rows)
