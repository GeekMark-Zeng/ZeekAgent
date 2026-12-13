"""Resolve only unambiguous, previously issued service coverage identities."""

from collections.abc import Iterable
from typing import Any, cast

from pydantic import JsonValue

from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.verification_coverage import CoverageRequirement


def issued_coverage(requirements: Iterable[CoverageRequirement]) -> dict[str, str]:
    """A short coverage ID must resolve to one frozen description across the selected checks."""
    labels: dict[str, set[str]] = {}
    for item in requirements:
        labels.setdefault(item.id, set()).add(item.requirement)
    return {key: next(iter(texts)) for key, texts in labels.items() if len(texts) == 1}


def coverage_context(
    context: str, retained: dict[str, Any], requirements: list[CoverageRequirement]
) -> str:
    if not requirements or not retained:
        return context
    tagged = canonical_json(
        cast(JsonValue, {**retained, "issued_coverage": issued_coverage(requirements)})
    )
    return tagged if len(tagged) <= 32768 else context


def coverage_identities(items: Iterable[dict[str, Any]]) -> dict[str, str]:
    candidates: dict[str, set[str]] = {}
    for item in items:
        coverage, criterion = item.get("coverage_id"), item.get("criterion_id")
        if isinstance(coverage, str) and isinstance(criterion, str):
            candidates.setdefault(coverage, set()).add(criterion)
    return {coverage: next(iter(keys)) for coverage, keys in candidates.items() if len(keys) == 1}
