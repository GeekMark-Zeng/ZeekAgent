"""Resolve only unambiguous, previously issued service coverage identities."""

from collections.abc import Iterable
from typing import Any


def coverage_identities(items: Iterable[dict[str, Any]]) -> dict[str, str]:
    candidates: dict[str, set[str]] = {}
    for item in items:
        coverage, criterion = item.get("coverage_id"), item.get("criterion_id")
        if isinstance(coverage, str) and isinstance(criterion, str):
            candidates.setdefault(coverage, set()).add(criterion)
    return {coverage: next(iter(keys)) for coverage, keys in candidates.items() if len(keys) == 1}
