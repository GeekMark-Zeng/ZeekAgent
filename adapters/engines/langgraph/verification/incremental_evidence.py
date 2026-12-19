"""Short citations for an explicit new judgment on an unchanged execution scenario."""

from collections import Counter
from dataclasses import dataclass
from typing import Any

from zeekagent.adapters.engines.langgraph.verification.evidence_index import EvidenceIndex
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.domain.verification import AcceptanceEvidence


@dataclass(frozen=True)
class ReviewObservations:
    """Only built for a service-owned review. Never look up a citation outside this request."""

    items: dict[str, AcceptanceEvidence]

    @classmethod
    def eligible(
        cls, scope: dict[str, Any], index: EvidenceIndex, snapshot: str
    ) -> "ReviewObservations":
        entries = scope.get("unchanged_acceptance_items")
        if not (
            scope.get("review_mode") == "follow_up"
            and scope.get("same_requirements") is True
            and scope.get("same_capture_policy") is True
            and isinstance(scope.get("after"), dict)
            and snapshot
            and scope["after"].get("digest") == snapshot
            and isinstance(entries, list)
        ):
            return cls({})
        issued = {canonical_json(ref) for ref in index.references.values()}
        rows: dict[str, AcceptanceEvidence] = {}
        counts: Counter[str] = Counter()
        for entry in entries:
            try:
                row = AcceptanceEvidence.model_validate(entry)
            except ValueError:
                continue
            identity = row.criterion_id or row.coverage_id
            if not identity:
                continue
            counts[identity] += 1
            if (
                row.status != "passed"
                or row.evidence_kind != "execution"
                or row.obligation_id
                or not row.dependency_paths
                or not row.scenario
                or not row.scenario.assertions
                or {ref.process_id for ref in row.scenario.assertions} != set(row.process_ids)
                or not all(
                    canonical_json(ref.model_dump(mode="json", exclude_none=True)) in issued
                    for ref in row.scenario.assertions
                )
            ):
                continue
            rows[identity] = row
        keys = {
            identity: "R" + content_digest([scope["after"], row.model_dump(mode="json")])[7:19]
            for identity, row in rows.items()
            if counts[identity] == 1
        }
        if len(set(keys.values())) != len(keys):
            return cls({})
        return cls({key: rows[identity] for identity, key in keys.items()})

    def labels(self, entries: list[dict[str, Any]]) -> list[str | None]:
        keys = {content_digest(row.model_dump(mode="json")): key for key, row in self.items.items()}
        return [keys.get(content_digest(item)) for item in entries]

    @classmethod
    def from_scope(cls, scope: dict[str, Any], index: EvidenceIndex) -> "ReviewObservations":
        if not scope.get("review_refs") or not isinstance(scope.get("after"), dict):
            return cls({})
        current = cls.eligible(scope, index, scope["after"].get("digest", ""))
        if current.labels(scope.get("unchanged_acceptance_items", [])) != scope["review_refs"]:
            return cls({})
        return current

    def offer(self, schema: dict[str, Any]) -> None:
        if not self.items:
            return
        items = schema["properties"]["acceptance_items"]
        variant = {
            "type": "object",
            "additionalProperties": False,
            "required": ["confirmed_observation", "status", "evidence"],
            "properties": {
                "confirmed_observation": {"type": "string", "enum": list(self.items)},
                "status": {"type": "string", "enum": ["passed"]},
                "evidence": {"type": "string", "minLength": 1, "maxLength": 4096},
            },
            "description": (
                "Only after rechecking a listed review_ref against current inputs and receipts, "
                "confirm its exact requirement, scenario, assertions and paths. State your own "
                "evidence. For a gap, change or new finding use a full item."
            ),
        }
        items["items"] = {"anyOf": [items["items"], variant]}

    def expand(self, candidate: Any) -> Any:
        """Resolve the immutable fields before ordinary citation, coverage and receipt checks."""
        if not self.items or not isinstance(candidate, dict):
            return candidate
        entries = candidate.get("acceptance_items")
        if not isinstance(entries, list):
            return candidate
        result = []
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict) or "confirmed_observation" not in entry:
                result.append(entry)
                continue
            key = entry["confirmed_observation"]
            if (
                not isinstance(key, str)
                or key not in self.items
                or key in seen
                or entry.keys() != {"confirmed_observation", "status", "evidence"}
                or entry["status"] != "passed"
                or not isinstance(entry["evidence"], str)
                or not entry["evidence"].strip()
            ):
                # Unknown, duplicate and mixed forms fail normal strict validation.
                return candidate
            seen.add(key)
            result.append(
                {**self.items[key].model_dump(mode="json"), "evidence": entry["evidence"]}
            )
        return {**candidate, "acceptance_items": result}
