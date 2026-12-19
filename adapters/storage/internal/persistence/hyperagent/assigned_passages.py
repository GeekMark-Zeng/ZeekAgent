"""Distinguish host-assigned acceptance excerpts from user-selected result references."""

from typing import Any, Literal

from pydantic import Field, ValidationError
from sqlalchemy import String, cast, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql.elements import ColumnElement

from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    mandates,
    source_spans,
    transitions,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import PositiveInt, StrictModel

_TRANSFER = "acceptance-owner:"


class AcceptanceScope(StrictModel):
    kind: Literal["acceptance_assignment"] = "acceptance_assignment"
    review_id: str
    source_digest: str
    ranges: list[tuple[int, int]]
    release_on_run: tuple[str, PositiveInt] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


def assignment_scope(refs: list[Any] | None) -> AcceptanceScope | None:
    entries = [v for v in refs or [] if isinstance(v, dict)]
    if not any(v.get("kind") == "acceptance_assignment" for v in entries):
        return None
    if len(entries) == 1:
        try:
            return AcceptanceScope.model_validate(entries[0])
        except ValidationError:
            pass
    raise ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The acceptance source needs review.",
        409,
        details={"reason": "source_revision_changed"},
    )


async def record_transfer(
    tx: Transaction,
    *,
    goal: str,
    requirement: str,
    review: str,
    plan: int,
    version: int,
    epoch: str,
    now: str,
) -> None:
    # The review keeps the immutable receipt. One indexed pointer fences outstanding deliveries
    # for this passage, including a transfer back to an owner that previously held the duty.
    command = insert(transitions).values(
        id=_TRANSFER + requirement,
        objective_id=goal,
        scope_kind="requirement",
        scope_id=requirement,
        cause_ref=review,
        expected_version=version,
        input_revision=plan,
        database_epoch=epoch,
        action="transfer_acceptance",
        status="applied",
        created_at=now,
        updated_at=now,
    )
    await tx.connection.execute(
        command.on_conflict_do_update(
            index_elements=[transitions.c.id],
            set_={
                "cause_ref": review,
                "expected_version": version,
                "input_revision": plan,
                "database_epoch": epoch,
                "updated_at": now,
                "version": transitions.c.version + 1,
            },
        )
    )


async def superseded_ranges(
    conn: AsyncConnection, objective: str, plan: int, source: str, assignment: AcceptanceScope
) -> set[tuple[int, int]]:
    keys = {_TRANSFER + f"{source}:{a}:{b}": (a, b) for a, b in assignment.ranges}
    t = transitions.c
    old = await conn.scalars(
        select(t.id).where(
            t.id.in_(keys),
            t.objective_id == objective,
            t.input_revision == plan,
            t.cause_ref != assignment.review_id,
        )
    )
    return {keys[key] for key in old}


def superseded_assignment(review: ColumnElement[str]) -> ColumnElement[bool]:
    s, latest = source_spans.c, transitions.alias("latest_acceptance_transfer")
    key = (
        _TRANSFER
        + s.source_input_id
        + ":"
        + cast(s.start_offset, String)
        + ":"
        + cast(s.end_offset, String)
    )
    return (
        select(latest.c.id)
        .where(
            latest.c.id == key,
            latest.c.objective_id == s.objective_id,
            latest.c.input_revision == s.plan_revision,
            latest.c.cause_ref != review,
        )
        .correlate(source_spans, mandates)
        .exists()
    )
