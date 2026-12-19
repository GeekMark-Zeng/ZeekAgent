"""Rebuild legacy, unowned reference projections from immutable local user messages."""

import asyncio
from bisect import bisect_left
from collections.abc import Sequence
from weakref import WeakValueDictionary

from sqlalchemy import JSON, delete, func, select, tuple_, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.completion import (
    publish_goal_completion,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.optional_sources import (
    optional_span,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_replacements import (
    historical_replacements,
    record_replacements,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    notifications,
    objectives,
    source_spans,
    transitions,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_planning import HyperSourceAssignment
from zeekagent.domain.hyper_reference_data import Extent, reference_records, within
from zeekagent.domain.hyper_source_text import locate_source_quote
from zeekagent.domain.serialization import content_digest, utc_now

_MARKER = "hyper_outcome_inventory_v2"
_DONE = -1
_s = source_spans.c
_unowned = (
    _s.owner_index.is_(None)
    & _s.evidence.is_(None)
    & ~_s.joint_required
    & (func.json_array_length(_s.participant_indices) == 0)
)


async def _protected(
    conn: AsyncConnection, goal: str, source: str, revision: int, text: str
) -> list[Extent] | None:
    t, j, n = transitions.c, jobs.c, notifications.c
    plans = (
        select(
            t.status,
            func.json_type(j.snapshot_json, "$.result.plan"),
            func.json_extract(j.snapshot_json, "$.result.plan.source_assignments", type_=JSON),
        )
        .select_from(transitions.outerjoin(jobs, j.id == t.job_id))
        .where(t.objective_id == goal, t.action == "coordinate_input", t.input_revision >= revision)
    )
    protected = []
    for status, kind, claims in await conn.execute(plans):
        if kind != "object":
            if status in {"proposed", "superseded"}:
                return None
            continue
        if claims is not None and not isinstance(claims, list):
            return None
        for claim in claims or ():
            if not isinstance(claim, dict) or "input_revision" not in claim:
                return None
            if claim["input_revision"] == revision:
                try:
                    binding = HyperSourceAssignment.model_validate(claim)
                    protected.append(locate_source_quote(text, binding.quote, binding.occurrence))
                except ValueError:
                    # An ambiguous or missing quote cannot identify an earlier obligation.
                    return None
    for scope in await conn.scalars(
        select(t.scope_id).where(
            t.objective_id == goal,
            t.action == "transfer_acceptance",
            t.scope_id.startswith(source + ":", autoescape=True),
        )
    ):
        try:
            _, start, end = scope.rsplit(":", 2)
            protected.append((int(start), int(end)))
        except ValueError:
            return None
    entry = func.json_each(n.source_refs, "$.outcomes").table_valued("value", joins_implicitly=True)
    published = (
        select(
            func.json_extract(entry.c.value, "$.start"), func.json_extract(entry.c.value, "$.end")
        )
        .select_from(notifications, entry)
        .where(
            n.objective_id == goal,
            n.purpose == "final",
            func.json_extract(entry.c.value, "$.source") == source,
        )
    )
    for start, end in await conn.execute(published):
        if (
            not isinstance(start, int)
            or not isinstance(end, int)
            or not 0 <= start < end <= len(text)
        ):
            return None
        protected.append((start, end))
    return protected


async def _unused(
    conn: AsyncConnection,
    goal: str,
    source: str,
    revision: int,
    text: str,
    records: Sequence[Extent],
) -> list[Extent]:
    pending = await conn.execute(
        select(_s.start_offset, _s.end_offset)
        .where(_s.source_input_id == source, _unowned, ~optional_span())
        .order_by(_s.start_offset)
    )
    candidates = [(start, end) for start, end in pending if within(records, start, end)]
    if not candidates:
        return []
    protected = await _protected(conn, goal, source, revision, text)
    if protected is None:
        return []
    # Original spans are disjoint. Protect every overlapping fragment of a historical citation.
    reserved = set()
    for start, end in protected:
        i = bisect_left(candidates, start + 1, key=lambda span: span[1])
        while i < len(candidates) and candidates[i][0] < end:
            reserved.add(candidates[i])
            i += 1
    return [span for span in candidates if span not in reserved]


async def _repair(database: Database, goal: str, version: int) -> bool:
    u = inputs.c
    changes: dict[str, list[Extent]] = {}
    # Classify immutable originals outside the writer lock. Only fetch messages with unowned rows.
    async with database.engine.connect() as conn:
        await conn.exec_driver_sql("BEGIN")
        original = (
            select(u.id, u.input_revision, u.text, u.content_digest)
            .where(
                u.objective_id == goal,
                u.issuer_kind == "user",
                u.input_revision >= restore_input_floor(goal),
                select(_s.start_offset).where(_s.source_input_id == u.id, _unowned).exists(),
            )
            .execution_options(yield_per=4)
        )
        async with conn.stream(original) as messages:
            async for source, revision, text, digest in messages:
                records = await asyncio.to_thread(reference_records, text)
                if records and content_digest(text) == digest:
                    if unused := await _unused(conn, goal, source, revision, text, records):
                        changes[source] = unused
        replacements = await historical_replacements(conn, goal)
    if not (changes or replacements):
        return True
    g = objectives.c
    async with database.transaction() as tx:
        changed = await tx.connection.scalar(
            update(objectives)
            .where(g.id == goal, g.version == version)
            .values(
                version=g.version + 1,
                requirements_revision=g.requirements_revision + 1,
                updated_at=utc_now().isoformat(),
            )
            .returning(g.version)
        )
        if changed is None:
            return False
        await record_replacements(tx.connection, replacements)
        for source, spans in changes.items():
            for index in range(0, len(spans), 250):
                await tx.connection.execute(
                    delete(source_spans).where(
                        _s.source_input_id == source,
                        _unowned,
                        tuple_(_s.start_offset, _s.end_offset).in_(spans[index : index + 250]),
                    )
                )
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed", payload={"objective_id": goal, "version": changed}
            )
        )
        await publish_goal_completion(tx, goal)
    return True


class ReferenceInventory:
    """Repair older goals in the background, prioritizing a goal opened by the user."""

    def __init__(self, database: Database):
        self.database = database
        self.after = _DONE
        self._last = 0
        self._opened: set[str] = set()
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    async def _save(self, position: int) -> None:
        async with self.database.transaction() as tx:
            marker = insert(service_meta).values(key=_MARKER, value_json=position)
            await tx.connection.execute(
                marker.on_conflict_do_update(
                    index_elements=[service_meta.c.key], set_={"value_json": position}
                )
            )
        self.after = position

    async def pending(self) -> bool:
        async with self.database.engine.connect() as conn:
            position = await conn.scalar(
                select(service_meta.c.value_json).where(service_meta.c.key == _MARKER)
            )
            if position == _DONE:
                return False
            self._last = await conn.scalar(select(func.max(objectives.c.position))) or 0
        self.after = int(position or 0)
        if self.after < self._last:
            return True
        await self._save(_DONE)
        return False

    async def ensure(self, goal: str) -> None:
        if self.after == _DONE or goal in self._opened:
            return
        g = objectives.c
        async with self._locks.setdefault(goal, asyncio.Lock()):
            while self.after != _DONE and goal not in self._opened:
                async with self.database.engine.connect() as conn:
                    version = await conn.scalar(
                        select(g.version).where(
                            g.id == goal,
                            g.position.between(self.after + 1, self._last),
                            g.closure == "open",
                            (g.input_revision > 1)
                            | select(_s.start_offset)
                            .where(_s.objective_id == g.id, _unowned)
                            .exists(),
                        )
                    )
                if version is None:
                    return
                if await _repair(self.database, goal, version):
                    self._opened.add(goal)
                    return

    async def run(self) -> None:
        g = objectives.c
        while self.after != _DONE:
            async with self.database.engine.connect() as conn:
                page = (
                    await conn.execute(
                        select(g.position, g.id)
                        .where(
                            g.position.between(self.after + 1, self._last),
                            g.closure == "open",
                            (g.input_revision > 1)
                            | select(_s.start_offset)
                            .where(_s.objective_id == g.id, _unowned)
                            .exists(),
                        )
                        .order_by(g.position)
                        .limit(16)
                    )
                ).all()
            for _, goal in page:
                await self.ensure(goal)
            await self._save(page[-1].position if len(page) == 16 else _DONE)
            self._opened.difference_update(goal for _, goal in page)
        self._opened.clear()
