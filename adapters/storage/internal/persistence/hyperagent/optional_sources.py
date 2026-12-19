"""Keep user-declared optional source ranges independent of model plans and workspace reports."""

from collections import defaultdict
from collections.abc import Collection
from typing import Any

from sqlalchemy import String, case, cast, func, insert, select, true, update
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, FromClause, Select
from sqlalchemy.sql.selectable import CTE

from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    plan_edges,
    source_spans,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.work_plan import (
    DEFERRED,
    readiness_values,
)

_KIND = "optional_outcomes"
_PREFIX = "optional-outcomes:"
_PAGE_CHARS = 1024
RECHECK_COMPLETION = "recheck_optional_completion"


async def record_optional(
    conn: AsyncConnection, source: str, ranges: list[tuple[int, int]]
) -> None:
    if not ranges:
        return
    u = inputs.c
    origin = (
        await conn.execute(
            select(
                u.objective_id, u.input_revision, u.content_digest, u.request_epoch, u.created_at
            ).where(u.id == source, u.issuer_kind == "user")
        )
    ).one()
    # A replan may split a clause at any character. Index each covered source page so a list
    # of thousands of outcomes never reparses the whole message's range array per row.
    pages: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for start, end in ranges:
        for page in range(start // _PAGE_CHARS, (end - 1) // _PAGE_CHARS + 1):
            pages[page].append((start, end))
    await conn.execute(
        insert(transitions),
        [
            dict(
                id=f"{_PREFIX}{source}:{page}",
                objective_id=origin.objective_id,
                scope_kind=_KIND,
                scope_id=origin.objective_id,
                cause_ref=f"{source}:{page}",
                expected_version=origin.input_revision,
                input_revision=origin.input_revision,
                action=_KIND,
                status="recorded",
                database_epoch=origin.request_epoch,
                coordinator_binding_snapshot={
                    "ranges": extents,
                    "source_digest": origin.content_digest,
                },
                created_at=origin.created_at,
                updated_at=origin.created_at,
            )
            for page, extents in pages.items()
        ],
    )


def has_optional(goal: str | ColumnElement[str]) -> ColumnElement[bool]:
    t = transitions.c
    return (
        select(t.id)
        .where(
            t.scope_kind == _KIND,
            t.scope_id == goal,
            t.action == _KIND,
            t.status == "recorded",
            t.input_revision >= restore_input_floor(goal),
        )
        .exists()
    )


def optional_span(table: FromClause = source_spans) -> ColumnElement[bool]:
    s = table.c
    declaration = transitions.alias("optional_declaration")
    origin = inputs.alias("optional_user_input")
    d, u = declaration.c, origin.c
    page_key = s.source_input_id + ":" + cast(s.start_offset // _PAGE_CHARS, String)
    bounds = func.json_each(d.coordinator_binding_snapshot, "$.ranges").table_valued("value")
    return (
        select(d.id)
        .select_from(declaration.join(origin, u.id == s.source_input_id).join(bounds, true()))
        .where(
            d.id == _PREFIX + page_key,
            d.cause_ref == page_key,
            d.scope_kind == _KIND,
            d.action == _KIND,
            d.status == "recorded",
            d.scope_id == s.objective_id,
            d.objective_id == s.objective_id,
            d.input_revision == s.source_revision,
            u.objective_id == s.objective_id,
            u.issuer_kind == "user",
            u.request_epoch == d.database_epoch,
            u.content_digest == d.coordinator_binding_snapshot["source_digest"].as_string(),
            func.json_extract(bounds.c.value, "$[0]") <= s.start_offset,
            func.json_extract(bounds.c.value, "$[1]") >= s.end_offset,
        )
        .correlate(table)
        .exists()
    )


def with_prerequisites(
    goal: str | ColumnElement[str],
    revision: int | ColumnElement[int],
    roots: Select[tuple[Any, ...]],
) -> CTE:
    e = plan_edges.c
    needed = roots.cte("required_work", recursive=True)
    return needed.union(
        select(e.upstream_index)
        .join(needed, needed.c.proposal_index == e.downstream_index)
        .where(e.objective_id == goal, e.input_revision == revision)
    )


def required_targets(
    goal: str | ColumnElement[str],
    revision: int | ColumnElement[int],
    *,
    include_new_requests: bool = False,
) -> CTE:
    """An optional task remains necessary if a required or unattributed task depends on it."""
    s, t = source_spans.c, target_resolutions.c
    members = func.json_each(s.participant_indices).table_valued("value")
    optional = optional_span()
    if include_new_requests:
        optional = optional & (s.source_revision < revision)
    purely_optional = (
        select(members.c.value)
        .select_from(source_spans.join(members, true()))
        .where(
            s.objective_id == goal,
            s.plan_revision == revision,
            s.source_revision >= restore_input_floor(goal),
        )
        .group_by(members.c.value)
        .having(func.min(case((optional, 1), else_=0)) == 1)
    )
    necessary = select(t.proposal_index).where(
        t.objective_id == goal,
        t.input_revision == revision,
        t.proposal_index.not_in(purely_optional),
    )
    return with_prerequisites(goal, revision, necessary)


async def activate_deferred(
    conn: AsyncConnection,
    goal: str,
    revision: int,
    now: str,
    requested: Collection[str] | None = None,
) -> None:
    """Reopen only explicitly requested work and its actual prerequisite chain."""
    if requested is not None and not requested:
        return
    if not await conn.scalar(select(has_optional(goal))):
        return
    w, t = work_items.c, target_resolutions.c
    deferred = (
        (w.objective_id == goal)
        & (w.input_revision == revision)
        & (w.dispatch_state == DEFERRED)
        & w.session_id.is_(None)
        & (w.management_state == "managed")
    )
    if not await conn.scalar(select(w.id).where(deferred).limit(1)):
        return
    plan = select(t.work_item_id).where(t.objective_id == goal, t.input_revision == revision)
    if requested is None:
        needed = required_targets(goal, revision, include_new_requests=True)
    else:
        roots = plan.with_only_columns(t.proposal_index).where(t.work_item_id.in_(requested))
        needed = with_prerequisites(goal, revision, roots)
    await conn.execute(
        update(work_items)
        .where(
            deferred, w.id.in_(plan.where(t.proposal_index.in_(select(needed.c.proposal_index))))
        )
        .values(**readiness_values(now), version=w.version + 1, updated_at=now)
    )
