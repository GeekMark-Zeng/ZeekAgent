"""Bind explicit additions to an active plan while preserving the actual user's input revision."""

from sqlalchemy import and_, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, FromClause

from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import transitions

ACTION = "extend_native_recipients"
PREFIX = "native_additions:"


def accepted_extension(receipt: FromClause, source: FromClause) -> ColumnElement[bool]:
    t, u = receipt.c, source.c
    return and_(
        t.id == PREFIX + u.id,
        t.action == ACTION,
        t.status == "accepted",
        t.scope_kind == "input",
        t.scope_id == u.id,
        t.cause_ref == u.id,
        t.objective_id == u.objective_id,
        t.expected_version == u.input_revision,
        t.database_epoch == u.request_epoch,
        u.issuer_kind == "user",
        u.delivery_state == "addressed",
    )


def extension_plan(source: FromClause) -> ColumnElement[int]:
    receipt = transitions.alias("native_additions")
    return (
        select(receipt.c.input_revision)
        .where(accepted_extension(receipt, source))
        .correlate_except(receipt)
        .scalar_subquery()
    )


def source_in_plan(source: FromClause, revision: ColumnElement[int]) -> ColumnElement[bool]:
    return or_(source.c.input_revision == revision, extension_plan(source) == revision)


def added_at(target: FromClause) -> ColumnElement[int]:
    receipt = transitions.alias("native_addition_source")
    t, x = receipt.c, target.c
    return (
        select(t.expected_version)
        .where(
            t.id == PREFIX + x.source_input_id,
            t.action == ACTION,
            t.status == "accepted",
            t.scope_kind == "input",
            t.scope_id == x.source_input_id,
            t.cause_ref == x.source_input_id,
            t.objective_id == x.objective_id,
            t.input_revision == x.input_revision,
        )
        .correlate_except(receipt)
        .scalar_subquery()
    )


async def record_extension(
    conn: AsyncConnection,
    objective: str,
    source: str,
    revision: int,
    plan: int,
    epoch: str,
    now: str,
    index_route: dict[str, object] | None,
) -> None:
    await conn.execute(
        insert(transitions).values(
            id=PREFIX + source,
            objective_id=objective,
            scope_kind="input",
            scope_id=source,
            cause_ref=source,
            action=ACTION,
            status="accepted",
            expected_version=revision,
            input_revision=plan,
            database_epoch=epoch,
            created_at=now,
            updated_at=now,
            coordinator_binding_snapshot={"index_route": index_route} if index_route else None,
        )
    )
