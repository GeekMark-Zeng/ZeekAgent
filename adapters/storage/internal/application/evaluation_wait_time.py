"""Estimate evaluation time excluding model waits from retained, read-only timing evidence."""

from datetime import datetime
from math import isfinite
from typing import Any

from zeekagent.adapters.storage.internal.application.phase_timings import covered

Interval = tuple[float, float]


def timestamp(value: Any) -> float | None:
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.timestamp() * 1000 if parsed.tzinfo is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


def milliseconds(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if isfinite(value) and value >= 0 else None
    return None


def active_windows(events: list[dict[str, Any]]) -> list[Interval]:
    windows = []
    start = None
    for event in events:
        at = timestamp(event.get("at"))
        if at is None or not isinstance(event.get("status"), str):
            return []
        if event["status"] == "running":
            if start is None:
                start = at
        elif start is not None:
            if at < start:
                return []
            windows.append((start, at))
            start = None
    # Unclosed or missing lifecycle evidence cannot establish a completed interval.
    return windows if start is None else []


def clipped(left: float, right: float, windows: list[Interval]) -> list[Interval]:
    return [
        (max(left, start), min(right, end))
        for start, end in windows
        if min(right, end) > max(left, start)
    ]


def adjusted_time(
    run: dict[str, Any], attempts: list[dict[str, Any]], events: list[dict[str, Any]]
) -> dict[str, Any]:
    windows = active_windows(events)
    waits: list[Interval] = []
    work: list[Interval] = []
    unknown = timeouts = unidentified_tools = 0
    invalid_interval = False
    for item in {item["id"]: item for item in attempts}.values():
        kind = item.get("kind")
        if kind not in {"model", "tool"}:
            continue
        left, right = timestamp(item.get("created_at")), timestamp(item.get("updated_at"))
        if left is None or right is None or right < left or item.get("status") == "running":
            invalid_interval = True
            unknown += int(kind == "model")
            continue
        if kind == "tool":
            # A parent join can contain a child's model wait. It is not independent work.
            if item.get("tool_name") != "wait_agent_tasks":
                work.extend(clipped(left, right, windows))
                unidentified_tools += int(not item.get("tool_name"))
            continue
        performance = item.get("output_performance") or {}
        duration = milliseconds(performance.get("duration_ms"))
        first = milliseconds(performance.get("first_output_ms"))
        timeout = (
            item.get("status") == "failed"
            and (item.get("error") or {}).get("code") == "model_timeout"
            and performance.get("observed_output_tokens") == 0
            and first is None
        )
        if (
            duration is None
            or (first is None and not timeout)
            or (first is not None and first > duration)
        ):
            unknown += 1
            # Unknown response timing must not be erased by a concurrent known wait.
            work.extend(clipped(left, right, windows))
            continue
        timeouts += int(timeout)
        # Legacy callback measurements begin before the attempt row is created.
        # Align their observed duration to that row; this remains an estimate,
        # not a network-dispatch or provider-queue measurement.
        leading = max(0.0, duration - (right - left))
        waiting = max(0.0, (duration if timeout else first or 0) - leading)
        end_wait = min(right, left + waiting)
        waits.extend(clipped(left, end_wait, windows))
        work.extend(clipped(end_wait, right, windows))
    observed = covered(waits)
    deduction = max(0.0, covered([*waits, *work]) - covered(work))
    elapsed = milliseconds(run.get("elapsed_ms"))
    available = (
        bool(windows)
        and not invalid_interval
        and run.get("status") in {"succeeded", "failed", "cancelled"}
        and elapsed is not None
        and round(deduction) <= round(elapsed)
    )
    return {
        "method": "observed_first_output_interval_union",
        "estimated": True,
        "active_elapsed_ms": elapsed,
        "observed_wait_union_ms": round(observed) if windows else None,
        "parallel_work_during_wait_ms": round(max(0.0, observed - deduction)) if windows else None,
        "deducted_wait_ms": round(deduction) if available else None,
        "net_elapsed_ms": round(elapsed - deduction) if available and elapsed is not None else None,
        "unmeasured_model_attempts": unknown,
        "unidentified_tool_attempts": unidentified_tools,
        "timeout_wait_attempts": timeouts,
        "coverage_complete": available and unknown == 0 and unidentified_tools == 0,
        "notice": "Exclude the union of observed waits before first text, reasoning or tool "
        "output, including no-output timeouts. Retain concurrent generation and tool work. "
        "Lifecycle pauses are not deducted twice. Missing first-output evidence remains "
        "unknown; known-only adjustment is an upper estimate when coverage is incomplete. "
        "Callback timing includes unseparated local preparation and hidden provider work. "
        "Retry backoff and post-first-output stalls are not separately deducted.",
    }
