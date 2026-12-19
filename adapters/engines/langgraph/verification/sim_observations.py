"""Compact, request-local submission fields for independently observed Sim results."""

from typing import Any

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
        field = AssignedSourcePatch.model_json_schema()["properties"]["source_bindings"]
        schema["properties"]["source_bindings"] = {
            **field,
            "minItems": len(parts),
            "maxItems": len(parts),
            "description": f"For {slot} supported by several items, submit this map instead "
            "of a duplicate aggregate item. "
            + field["description"]
            + " source_passages (quoted data): "
            + canonical_json([*parts]),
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
