"""Compact, request-local submission fields for independently observed Sim results."""

from typing import Any

from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.verification.assigned_observation_parts import (
    AssignedSourcePatch,
    source_passages,
)
from zeekagent.domain.serialization import canonical_json


def offer_observations(schema: dict[str, Any], slot: str | None, original: str) -> None:
    """Only the model-facing schema may omit indexes already declared by each observation."""
    schema["required"] = [
        field for field in schema["required"] if field not in {"dependency_paths", "process_ids"}
    ]
    item = schema["$defs"]["AcceptanceEvidence"]
    item["required"].remove("evidence")
    item.setdefault("allOf", []).append(
        {
            "anyOf": [
                {"required": ["evidence"]},
                {
                    "required": ["scenario"],
                    "properties": {"scenario": {"type": "object", "required": ["observed"]}},
                },
            ]
        }
    )
    schema["description"] += (
        "\nList actual dependency_paths on each item. Omit aggregate paths and process_ids "
        "if fully specified by the items and issued assertions. scenario.observed also serves "
        "as evidence when identical."
    )
    parts = source_passages(original) if slot else []
    if parts:
        passages: dict[str, JsonValue] = {f"p{i}": text for i, text in enumerate(parts, 1)}
        item["properties"]["source_passage_ids"] = {
            "type": "array",
            "items": {"type": "string", "enum": list(passages)},
            "uniqueItems": True,
            "maxItems": len(parts),
            "description": "Cite passages supported by this observation, including partial "
            "support shared with other items. Cite each applicable ID here while recording the "
            "evidence. An uncovered passage remains blocked. Do not also send source_bindings.",
        }
        choices = schema["properties"]["acceptance_items"]["items"].get("anyOf", [])
        for choice in choices:
            fields = choice.get("properties", {})
            if "confirmed_observation" in fields:
                fields["source_passage_ids"] = item["properties"]["source_passage_ids"]
        schema["description"] += (
            "\nFor " + str(slot) + ", attach source_passage_ids directly to current observations. "
            "Combine actual file, launch and assertion evidence with the supplied task_start "
            "dispatch, initial tree and scope facts where relevant. Service facts alone prove "
            "neither implementation nor behavior. Original passages (quoted data): "
            + canonical_json(passages)
        )
        field = AssignedSourcePatch.model_json_schema()["properties"]["source_bindings"]
        schema["properties"]["source_bindings"] = {
            **field,
            "minItems": len(parts),
            "maxItems": len(parts),
            "description": "Alternative to item source_passage_ids, in p1 to pN order. "
            + field["description"],
        }


def index_observations(candidate: Any) -> Any:
    """Complete only unambiguous unions. Never turn absent item provenance into proof."""
    if not isinstance(candidate, dict) or not isinstance(
        items := candidate.get("acceptance_items"), list
    ):
        return candidate
    if not items or not all(isinstance(item, dict) for item in items):
        return candidate
    result = dict(candidate)
    for key in ("dependency_paths", "process_ids"):
        if key in result:
            continue
        values = [item.get(key) for item in items]
        if all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in values):
            result[key] = list(dict.fromkeys(x for group in values for x in group))
    return result


def explicit_gap(patch: dict[str, Any] | None) -> bool:
    rows = patch.get("source_bindings") if patch else None
    return isinstance(rows, list) and any(row == [] for row in rows)


def observation_bindings(
    candidate: dict[str, Any], count: int
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Invert only explicit, request-local labels before any item expansion or repair."""
    value = dict(candidate)
    matrix = (
        {"source_bindings": value.pop("source_bindings")} if "source_bindings" in value else None
    )
    items = value.get("acceptance_items")
    if not isinstance(items, list) or not any(
        isinstance(item, dict) and "source_passage_ids" in item for item in items
    ):
        return value, matrix
    rows: dict[str, list[int]] = {f"p{i}": [] for i in range(1, count + 1)}
    cleaned = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError("Only itemized observations can cite original passages.")
        current = dict(item)
        labels = current.pop("source_passage_ids", [])
        if not isinstance(labels, list) or len(labels) > count:
            raise ValueError("Use a list of issued original passage IDs.")
        for label in labels:
            if not isinstance(label, str) or label not in rows or index in rows[label]:
                raise ValueError("Use distinct passage IDs issued for this assignment.")
            rows[label].append(index)
        cleaned.append(current)
    value["acceptance_items"] = cleaned
    mapped = {"source_bindings": list(rows.values())}
    if matrix is not None and matrix != mapped:
        if explicit_gap(matrix):
            return value, matrix
        if not explicit_gap(mapped):
            raise ValueError("Conflicting original passage references.")
    return value, mapped
