"""Keep an authenticated link from a retired original to the user input that replaced it."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import String, cast, func, select, true, tuple_
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, FromClause

from zeekagent.adapters.storage.internal.persistence.hyperagent.delivery_reporting import (
    reporting_records,
    work_from_record,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    source_spans,
    transitions,
)
from zeekagent.domain.hyper_planning import HyperSourceAssignment
from zeekagent.domain.hyper_replacements import (
    UserReplacement,
    matching_originals,
    requested_replacements,
)
from zeekagent.domain.hyper_source_text import locate_source_quote
from zeekagent.domain.serialization import content_digest

_KIND = "replace_user_outcome"
_PAGE = 1024


@dataclass(frozen=True)
class Original:
    source: str
    revision: int
    digest: str
    start: int
    end: int


@dataclass(frozen=True)
class ReplacementScope:
    plan: int
    manifest: int
    changes: list[tuple[Original, UserReplacement]]


def has_replacements(goal: str | ColumnElement[str]) -> ColumnElement[bool]:
    d = transitions.c
    return (
        select(d.id)
        .where(d.scope_kind == _KIND, d.scope_id == goal, d.action == _KIND, d.status == "recorded")
        .exists()
    )


def replacement_source(
    table: FromClause = source_spans,
    *,
    before: int | None = None,
) -> ColumnElement[str | None]:
    s = table.c
    marked, original, author = (
        transitions.alias("source_replacement"),
        inputs.alias("previous_instruction"),
        inputs.alias("replacement_instruction"),
    )
    d, u, a = marked.c, original.c, author.c
    binding = d.coordinator_binding_snapshot
    bounds = func.json_each(binding, "$.ranges").table_valued("value")
    page = s.source_input_id + ":" + cast(s.start_offset // _PAGE, String)
    query = (
        select(a.id)
        .select_from(
            marked.join(original, u.id == s.source_input_id)
            .join(author, a.id == binding["replacement"].as_string())
            .join(bounds, true())
        )
        .where(
            d.scope_kind == _KIND,
            d.scope_id == s.objective_id,
            d.cause_ref == page,
            d.objective_id == s.objective_id,
            d.action == _KIND,
            d.status == "recorded",
            d.expected_version == s.source_revision,
            d.input_revision > s.source_revision,
            u.objective_id == s.objective_id,
            u.issuer_kind == "user",
            u.input_revision == s.source_revision,
            a.objective_id == s.objective_id,
            a.issuer_kind == "user",
            a.input_revision == d.input_revision,
            u.request_epoch == d.database_epoch,
            a.request_epoch == d.database_epoch,
            u.content_digest == binding["previous_digest"].as_string(),
            a.content_digest == binding["replacement_digest"].as_string(),
            func.json_extract(bounds.c.value, "$[0]") <= s.start_offset,
            func.json_extract(bounds.c.value, "$[1]") >= s.end_offset,
        )
        .correlate(table)
    )
    if before is not None:
        query = query.where(d.input_revision < before)
    return query.order_by(d.input_revision).limit(1).scalar_subquery()


async def resolve_replacements(
    conn: AsyncConnection,
    goal: str,
    epoch: str,
    edits: list[UserReplacement],
    *,
    through: int | None = None,
    previous_changes: set[tuple[str, int, int]] | None = None,
) -> ReplacementScope | None:
    g, u, s, t = objectives.c, inputs.c, source_spans.c, transitions.c
    state = (
        await conn.execute(
            select(g.input_revision, g.requirements_revision).where(
                g.id == goal, ~g.review_required
            )
        )
    ).first()
    if not state:
        return None
    ceiling = state.input_revision if through is None else through
    ordinary = select(t.id).where(
        t.objective_id == goal,
        t.cause_ref == u.id,
        t.action == "coordinate_input",
        t.scope_kind == "objective",
        t.scope_id == goal,
        t.input_revision == u.input_revision,
    )
    messages = (
        select(u.id, u.input_revision, u.text, u.content_digest)
        .where(
            u.objective_id == goal,
            u.request_epoch == epoch,
            u.issuer_kind == "user",
            u.input_revision.between(restore_input_floor(goal), ceiling),
            ordinary.exists(),
        )
        .execution_options(yield_per=4)
    )
    found: dict[int, list[Original]] = defaultdict(list)
    async with conn.stream(messages) as rows:
        async for source, rev, text, digest in rows:
            matches = list(matching_originals(text, edits))
            if not matches or content_digest(text) != digest:
                continue
            for offset in range(0, len(matches), 250):
                batch = matches[offset : offset + 250]
                spans = set(
                    (
                        await conn.execute(
                            select(s.start_offset, s.end_offset).where(
                                s.source_input_id == source,
                                s.objective_id == goal,
                                s.source_revision == rev,
                                tuple_(s.start_offset, s.end_offset).in_(
                                    [(a, b) for _, a, b in batch]
                                ),
                                replacement_source(before=ceiling + 1).is_(None),
                            )
                        )
                    ).tuples()
                )
                for index, start, end in batch:
                    if (
                        (start, end) in spans
                        and len(found[index]) < 2
                        and (not previous_changes or (source, start, end) not in previous_changes)
                    ):
                        found[index].append(Original(source, rev, digest, start, end))
    unique = [(matches[0], edits[i]) for i, matches in found.items() if len(matches) == 1]
    counts: dict[Original, int] = defaultdict(int)
    for previous, _ in unique:
        counts[previous] += 1
    return ReplacementScope(
        state.input_revision,
        state.requirements_revision,
        [(old, edit) for old, edit in unique if counts[old] == 1],
    )


def replacement_records(
    goal: str,
    source: str,
    revision: int,
    epoch: str,
    digest: str,
    now: str,
    changes: Sequence[tuple[Original, UserReplacement]],
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, int], list[list[int]]] = defaultdict(list)
    originals = {}
    for old, edit in changes:
        originals[old.source] = old
        for page in range(old.start // _PAGE, (old.end - 1) // _PAGE + 1):
            grouped[old.source, page].append([old.start, old.end, edit.start, edit.end])
    records = []
    for (previous, page), ranges in grouped.items():
        old = originals[previous]
        page_id = f"{previous}:{page}"
        records.append(
            dict(
                id=f"outcome-replacement:{source}:{page_id}",
                objective_id=goal,
                scope_kind=_KIND,
                scope_id=goal,
                cause_ref=page_id,
                expected_version=old.revision,
                input_revision=revision,
                database_epoch=epoch,
                action=_KIND,
                status="recorded",
                created_at=now,
                updated_at=now,
                coordinator_binding_snapshot=dict(
                    previous_digest=old.digest,
                    replacement=source,
                    replacement_digest=digest,
                    ranges=ranges,
                ),
            )
        )
    return records


async def record_replacements(conn: AsyncConnection, records: list[dict[str, Any]]) -> None:
    if records:
        await conn.execute(insert(transitions).on_conflict_do_nothing(), records)


async def historical_replacements(conn: AsyncConnection, goal: str) -> list[dict[str, Any]]:
    u, t, s = inputs.c, transitions.c, source_spans.c
    sources = (
        select(u.id, u.text, u.input_revision, u.request_epoch, u.content_digest, u.created_at)
        .where(
            u.objective_id == goal,
            u.issuer_kind == "user",
            u.input_revision > restore_input_floor(goal),
            select(t.id)
            .where(
                t.objective_id == goal,
                t.scope_kind == "objective",
                t.scope_id == goal,
                t.cause_ref == u.id,
                t.action == "coordinate_input",
                t.status == "proposed",
            )
            .exists(),
        )
        .order_by(u.input_revision)
        .execution_options(yield_per=4)
    )
    receipts: list[dict[str, Any]] = []
    taken: set[tuple[str, int, int]] = set()
    async with conn.stream(sources) as result:
        async for source, text, revision, epoch, digest, now in result:
            edits = requested_replacements(text)
            if not edits or content_digest(text) != digest:
                continue
            private = await reporting_records(conn, goal, [source])
            if source in private:
                edits = requested_replacements(work_from_record(text, private[source]))
            if not edits:
                continue
            scope = await resolve_replacements(
                conn, goal, epoch, edits, through=revision - 1, previous_changes=taken
            )
            if not scope or not scope.changes:
                continue
            # An old release may still have a live allocation for this original. A historical
            # projection cannot cancel it or reinterpret its participants on a running task.
            changes = []
            for old, change in scope.changes:
                conflict = (
                    select(s.source_input_id)
                    .where(
                        s.source_input_id == old.source,
                        s.start_offset < old.end,
                        s.end_offset > old.start,
                        s.plan_revision == scope.plan,
                        s.owner_index.is_not(None)
                        | (func.json_array_length(s.participant_indices) > 0),
                    )
                    .exists()
                )
                successor = (
                    select(s.source_input_id)
                    .where(
                        s.source_input_id == source,
                        s.source_revision == revision,
                        s.start_offset <= change.start,
                        s.end_offset >= change.end,
                    )
                    .exists()
                )
                if await conn.scalar(select(successor & ~conflict)):
                    changes.append((old, change))
                    taken.add((old.source, old.start, old.end))
            receipts.extend(
                replacement_records(goal, source, revision, epoch, digest, now, changes)
            )
    fresh: list[dict[str, Any]] = []
    for index in range(0, len(receipts), 250):
        batch = receipts[index : index + 250]
        existing = set(await conn.scalars(select(t.id).where(t.id.in_([r["id"] for r in batch]))))
        fresh.extend(r for r in batch if r["id"] not in existing)
    return fresh


async def allocates_replaced_work(
    conn: AsyncConnection,
    goal: str,
    revision: int,
    assignments: Sequence[HyperSourceAssignment],
) -> bool:
    historic = [
        a
        for a in assignments
        if a.input_revision < revision and (a.owner_index is not None or a.participant_indices)
    ]
    if not historic or not await conn.scalar(select(has_replacements(goal))):
        return False
    s, u = source_spans.c, inputs.c
    selected = {a.input_revision for a in historic}
    retired: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for rev, start, end in await conn.execute(
        select(s.source_revision, s.start_offset, s.end_offset).where(
            s.objective_id == goal,
            s.source_revision.in_(selected),
            replacement_source().is_not(None),
        )
    ):
        retired[rev].append((start, end))
    if not retired:
        return False
    texts = dict(
        (
            await conn.execute(
                select(u.input_revision, u.text).where(
                    u.objective_id == goal,
                    u.issuer_kind == "user",
                    u.input_revision.in_(retired),
                )
            )
        )
        .tuples()
        .all()
    )
    for claim in historic:
        if claim.input_revision in retired:
            start, end = locate_source_quote(
                texts[claim.input_revision], claim.quote, claim.occurrence
            )
            if any(start < right and left < end for left, right in retired[claim.input_revision]):
                return True
    return False
