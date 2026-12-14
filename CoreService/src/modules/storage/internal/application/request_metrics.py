"""Aggregate bounded model observations. Never copy prompt text or tool arguments."""

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

CATEGORIES = frozenset(
    {
        "intent",
        "summary",
        "job",
        "probe",
        "report_correction",
        "verification",
        "implementation",
        "repair",
        "delivery",
        "agent",
        "unknown",
    }
)
ESTIMATES = (
    "system_tokens",
    "conversation_tokens",
    "tool_result_tokens",
    "tool_tokens",
    "response_format_tokens",
)
DETAILS = (
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "cache_read_tokens",
    "cache_creation_tokens",
    "reasoning_tokens",
)


def _sum(values: list[int | None]) -> int | None:
    if not values or any(type(v) is not int or v < 0 for v in values):
        return None
    return sum(v for v in values if v is not None)


def _total(rows: list[dict[str, Any]], fields: tuple[str, ...]) -> dict[str, int | None]:
    return {key: _sum([row.get(key) for row in rows]) for key in fields}


def _observed(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Only partial fields get a separate lower bound. Zero and missing are distinct."""
    partial = {}
    for key in DETAILS:
        known = [v for row in rows if type(v := row.get(key)) is int and v >= 0]
        if 0 < len(known) < len(rows):
            partial[key] = {"known_sum": sum(known), "reported_requests": len(known)}
    return {"partial_usage": partial} if partial else {}


def request_metrics(
    records: Iterable[tuple[str, bool, dict[str, Any], dict[str, Any]]],
) -> dict[str, Any]:
    """Group once per actual attempt. Actor and activity are independent partitions."""
    observed: dict[str, dict[str, Any]] = {}
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    estimates: list[dict[str, Any]] = []
    for identity, child, usage, estimate in records:
        if identity in observed:
            continue
        observed[identity] = usage
        kind = estimate.get("activity")
        if not isinstance(kind, str) or kind not in CATEGORIES:
            kind = "unknown"
        groups["actor", "child" if child else "main"].append(usage)
        groups["activity", kind].append(usage)
        estimates.append(estimate)
    result: dict[str, Any] = {
        "requests": len(observed),
        **_observed(list(observed.values())),
        "actor": {},
        "activity": {},
        "input_estimates": _total(estimates, ESTIMATES),
    }
    for (scope, name), values in groups.items():
        result[scope][name] = {
            "requests": len(values),
            **_total(values, DETAILS),
            **_observed(values),
        }
    return result
