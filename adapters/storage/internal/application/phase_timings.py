"""Attribute observed phase wall time without summing overlapping parallel attempts."""

from datetime import datetime
from typing import Any

from pydantic import JsonValue
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.execution_tables import attempts, invocations
from zeekagent.adapters.storage.internal.persistence.run_repository import run_event, save_run
from zeekagent.adapters.storage.internal.persistence.tables import events
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.runs import PhaseSummary, Run

METRICS = (
    "wall_ms",
    "span_ms",
    "suspended_ms",
    "model_ms",
    "tool_ms",
    "overlap_ms",
    "unattributed_ms",
    "model_calls",
    "tool_calls",
)


def without_timing(phase: PhaseSummary) -> PhaseSummary:
    return phase.model_copy(
        update={"details": {key: value for key, value in phase.details.items() if key != "timing"}}
    )


def covered(intervals: list[tuple[float, float]]) -> float:
    end = total = 0.0
    for start, stop in sorted(intervals):
        total += max(0.0, stop - max(start, end))
        end = max(end, stop)
    return total


async def active_intervals(
    connection: AsyncConnection, run_id: str, generation: int, start: datetime, now: datetime
) -> list[tuple[float, float]]:
    """Exclude persisted suspension intervals while preserving one phase identity."""
    rows = (
        await connection.execute(
            select(events.c.committed_at, events.c.payload_json)
            .where(
                events.c.run_id == run_id,
                events.c.generation == generation,
                events.c.type.in_(["run.status", "run.finished"]),
                events.c.committed_at >= start.isoformat(),
                events.c.committed_at <= now.isoformat(),
            )
            .order_by(events.c.sequence)
        )
    ).all()
    span = max(0.0, (now - start).total_seconds() * 1000)
    active = True
    cursor = 0.0
    intervals = []
    for timestamp, payload in rows:
        if not isinstance(payload.get("status"), str):
            continue
        at = min(
            span, max(cursor, (datetime.fromisoformat(timestamp) - start).total_seconds() * 1000)
        )
        if active:
            intervals.append((cursor, at))
        cursor, active = at, payload["status"] == "running"
    if active:
        intervals.append((cursor, span))
    return intervals


async def phase_timing(
    connection: AsyncConnection,
    run_id: str,
    generation: int,
    phase: PhaseSummary,
    previous: PhaseSummary | None,
    now: datetime,
    *,
    invocation_id: str | None = None,
) -> PhaseSummary:
    prior = previous.details.get("timing") if previous else None
    old: dict[str, Any] = prior if isinstance(prior, dict) else {}
    closed = previous is not None and previous.status != "started" and bool(old)
    resumed: str | None = None
    if closed and phase.status != "started":
        # A native checkpoint resumes inside a node and need not replay its phase-start event.
        # Only a persisted continuation can reopen failed timing; verdict edits stay idempotent.
        if (
            previous is not None
            and previous.status == "failed"
            and phase.status in {"completed", "failed"}
            and old.get("start_observed") is True
            and isinstance(old.get("finished_at"), str)
        ):
            transitions = await connection.execute(
                select(events.c.committed_at, events.c.payload_json)
                .where(
                    events.c.run_id == run_id,
                    events.c.generation == generation,
                    events.c.type.in_(["run.status", "run.finished"]),
                    events.c.committed_at >= old["finished_at"],
                    events.c.committed_at <= now.isoformat(),
                )
                .order_by(events.c.sequence)
            )
            stopped = False
            for timestamp, payload in transitions:
                status = payload.get("status")
                if not isinstance(status, str):
                    continue
                if stopped and status == "running":
                    resumed = timestamp
                    break
                # Repeated running events are heartbeats, not checkpoint continuations.
                stopped = status != "running"
        if resumed is None:
            return phase.model_copy(update={"details": {**phase.details, "timing": old}})
    accumulated = (
        {key: old.get(key, 0) for key in METRICS} if closed else old.get("accumulated", {})
    )
    accumulated = accumulated if isinstance(accumulated, dict) else {}
    start = now
    saved_start = resumed if closed else old.get("cycle_started_at", old.get("started_at"))
    if isinstance(saved_start, str):
        try:
            parsed = datetime.fromisoformat(saved_start)
            if parsed.tzinfo is not None and parsed <= now:
                start = parsed
        except ValueError:
            pass
    observed = old.get("start_observed") is True or phase.status == "started"
    timing: dict[str, JsonValue] = {
        "format": "zeek.phase-timing/1",
        "started_at": old.get("started_at", start.isoformat()),
        "cycle_started_at": start.isoformat(),
        "cycle_count": int(old.get("cycle_count", 1 if old else 0))
        + int(closed or not old and phase.status == "started"),
        "accumulated": accumulated,
        "start_observed": observed,
    }
    if phase.status != "started":
        span = max(0.0, (now - start).total_seconds() * 1000)
        windows = await active_intervals(connection, run_id, generation, start, now)
        wall = covered(windows)
        model: list[tuple[float, float]] = []
        tool: list[tuple[float, float]] = []
        counts = {"model": 0, "tool": 0}
        scoped = (
            select(invocations.c.id)
            .where(invocations.c.id == invocation_id)
            .cte("phase_invocations", recursive=True)
        )
        scoped = scoped.union_all(
            select(invocations.c.id).join(scoped, invocations.c.parent_id == scoped.c.id)
        )
        rows = (
            (
                await connection.execute(
                    select(
                        attempts.c.kind,
                        attempts.c.created_at,
                        attempts.c.updated_at,
                        attempts.c.status,
                    )
                    .join(invocations, invocations.c.id == attempts.c.invocation_id)
                    .where(
                        attempts.c.run_id == run_id,
                        invocations.c.generation == generation,
                        *(
                            [invocations.c.id.in_(select(scoped.c.id))]
                            if invocation_id is not None
                            else []
                        ),
                        attempts.c.kind.in_(["model", "tool"]),
                        attempts.c.created_at <= now.isoformat(),
                        or_(
                            attempts.c.updated_at >= start.isoformat(),
                            attempts.c.status == "running",
                        ),
                    )
                )
            ).all()
            if observed
            else []
        )
        for kind, created_at, updated_at, status in rows:
            left = datetime.fromisoformat(created_at)
            right = now if status == "running" else datetime.fromisoformat(updated_at)
            lower = max(0.0, (left - start).total_seconds() * 1000)
            upper = min(span, (right - start).total_seconds() * 1000)
            clipped = [
                (max(lower, begin), min(upper, end))
                for begin, end in windows
                if min(upper, end) >= max(lower, begin)
            ]
            if not clipped:
                continue
            counts[kind] += 1
            (model if kind == "model" else tool).extend(clipped)
        model_ms, tool_ms, busy = covered(model), covered(tool), covered([*model, *tool])
        timing.update(
            finished_at=now.isoformat(),
            wall_ms=round(wall),
            span_ms=round(span),
            suspended_ms=round(max(0.0, span - wall)),
            model_ms=round(model_ms),
            tool_ms=round(tool_ms),
            overlap_ms=round(max(0.0, model_ms + tool_ms - busy)),
            unattributed_ms=round(max(0.0, wall - busy)),
            model_calls=counts["model"],
            tool_calls=counts["tool"],
        )
        for key in METRICS:
            value = accumulated.get(key, 0)
            current = timing.get(key)
            if (
                isinstance(current, int)
                and isinstance(value, (int, float))
                and not isinstance(value, bool)
            ):
                timing[key] = current + int(value)
    return phase.model_copy(update={"details": {**phase.details, "timing": timing}})


async def close_open_phases(
    transaction: Transaction, run: Run, reason: str | None, now: datetime
) -> Run:
    closed: list[PhaseSummary] = []
    phases = []
    for phase in run.phases:
        if phase.generation == run.generation and phase.status == "started":
            phase = await phase_timing(
                transaction.connection,
                run.id,
                run.generation,
                phase.model_copy(
                    update={
                        "status": "failed",
                        "reason": reason or "The run ended before this phase completed.",
                    }
                ),
                phase,
                now,
            )
            closed.append(phase)
        phases.append(phase)
    if not closed:
        return run
    updated = await save_run(transaction, run.model_copy(update={"phases": phases}))
    for phase in closed:
        await run_event(
            transaction, updated, "phase.change", phase.model_dump(mode="json", exclude={"usage"})
        )
    return updated
