"""Deterministic Run-lifetime State merges for native LangGraph reducer channels."""

from copy import deepcopy
from functools import partial
from math import isfinite
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import canonical_json


def conflict() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT, "Concurrent or accumulated State values conflict.", 409
    )


def merge_disjoint(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(left, dict) or not isinstance(right, dict):
        raise conflict()
    merged = deepcopy(left)
    for key, value in right.items():
        if key in merged and canonical_json(merged[key]) != canonical_json(value):
            raise conflict()
        merged[key] = deepcopy(value)
    return merged


def unique_by_id(
    left: list[dict[str, Any]], right: list[dict[str, Any]], *, id_field: str = "id"
) -> list[dict[str, Any]]:
    if not isinstance(left, list) or not isinstance(right, list):
        raise conflict()
    items: dict[tuple[int, Any], dict[str, Any]] = {}
    for item in [*left, *right]:
        if not isinstance(item, dict) or id_field not in item:
            raise conflict()
        identifier = item[id_field]
        if isinstance(identifier, bool) or not isinstance(identifier, (str, int, float)):
            raise conflict()
        if isinstance(identifier, float) and not isfinite(identifier):
            raise conflict()
        key = (1 if isinstance(identifier, str) else 0, identifier)
        if key in items and canonical_json(items[key]) != canonical_json(item):
            raise conflict()
        items[key] = deepcopy(item)
    return [items[key] for key in sorted(items)]


def unique_reducer(id_field: str = "id") -> Any:
    return partial(unique_by_id, id_field=id_field)
