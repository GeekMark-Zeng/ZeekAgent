"""Resolve the model routes shared by all original inputs that contributed to a plan."""

from sqlalchemy import and_, bindparam, select, union_all
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, FromClause

from zeekagent.domain.hyper_inquiries import NON_PLANNING_STATES
from zeekagent.modules.contracts.api.coordinator_models import CoordinationIndexRoute
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    mandates,
    transitions,
)

_origin = inputs.alias("dispatch_input")
_issued = mandates.alias("dispatch_mandate")
active_source_mandate = and_(
    mandates.c.id == "mandate:" + inputs.c.id,
    mandates.c.objective_id == inputs.c.objective_id,
    mandates.c.issuer_ref == inputs.c.id,
    mandates.c.revocation_epoch == inputs.c.control_epoch,
    mandates.c.status == "active",
)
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
                inputs.c.input_revision >= restore_input_floor(_origin.c.objective_id),
                inputs.c.issuer_kind == "user",
                inputs.c.delivery_state.not_in(("addressed", *NON_PLANNING_STATES)),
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


_command = inputs.alias("received_command")
_received_routes = (
    select(mandates.c.allowed_model_routes)
    .select_from(
        transitions.join(_command, _command.c.id == transitions.c.cause_ref)
        .join(inputs, inputs.c.id == _command.c.parent_input_id)
        .outerjoin(mandates, active_input_mandate(_command))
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


async def source_model_routes(
    connection: AsyncConnection, mandate: str, *, work_item: str | None = None
) -> dict[str, str]:
    sources = (
        union_all(_contributing_routes, _received_routes) if work_item else _contributing_routes
    )
    grants = await connection.scalars(sources, {"mandate": mandate, "item": work_item})
    common: dict[str, str] | None = None
    for allowed in grants:
        if not allowed:
            return {}
        common = (
            dict(allowed)
            if common is None
            else {
                provider: digest
                for provider, digest in common.items()
                if allowed.get(provider) == digest
            }
        )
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
    expected = grant.model_dump(mode="json")
    rows = (await conn.scalars(union_all(original, received))).all()
    return bool(rows) and all((value or {}).get("index_route") == expected for value in rows)
