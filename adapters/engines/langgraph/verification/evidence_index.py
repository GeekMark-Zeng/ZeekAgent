"""Resolve only explicit citations to assertions in the current service-owned evidence set.

Short IDs address immutable observations, never pass a check. Receipt admission still verifies
ownership, environment, current inputs, successful execution and the actual assertion.
"""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import ToolMessage

from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.domain.verification_coverage import AssertionReference


@dataclass(frozen=True)
class EvidenceIndex:
    references: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def from_receipts(
        cls, receipts: Mapping[str, dict[str, Any]], snapshot: str
    ) -> "EvidenceIndex":
        """Only call with reusable_processes or a successful local validation receipt."""
        entries: dict[str, dict[str, Any]] = {}
        collisions: set[str] = set()
        for identity, row in receipts.items():
            if not (
                identity
                and row.get("id") == identity
                and row.get("snapshot_digest") == snapshot
                and snapshot
                and row.get("run_id")
                and row.get("invocation_id")
                and row.get("execution_scope") == "readonly_snapshot"
                and row.get("status") == "exited"
                and row.get("termination_reason") == "completed"
                and type(row.get("exit_code")) is int
                and row["exit_code"] == 0
            ):
                continue
            inputs = row.get("closed_input_paths") or []
            assertions = row.get("assertion_references") or []
            candidates = [
                item.get("reference")
                for item in assertions
                if isinstance(item, dict)
                and item.get("status") == "success"
                and isinstance(item.get("reference"), dict)
                and item["reference"].get("browser_step") is not None
            ]
            support = row.get("assertion_support")
            if isinstance(support, dict) and support.get("kind") == "named_test_inputs":
                candidates.extend(
                    ref
                    for ref in support.get("observed_candidates", [])
                    if isinstance(ref, dict) and ref.get("test_path") in inputs
                )
            for raw in candidates:
                try:
                    ref = AssertionReference.model_validate(raw)
                except ValueError:
                    continue
                if ref.process_id != identity:
                    continue
                value = ref.model_dump(mode="json", exclude_none=True)
                code = (
                    "E"
                    + content_digest(
                        {
                            "source": identity,
                            "run": row["run_id"],
                            "owner": row["invocation_id"],
                            # A compatible later tree can reuse the same immutable validation.
                            # Reusing the alias never exempts the new tree from input checks.
                            "snapshot": row.get("validation_snapshot_id") or snapshot,
                            "operation": row.get("operation_id"),
                            "assertion": value,
                        }
                    )[7:19]
                )
                if code in entries and value != entries[code]:
                    collisions.add(code)
                entries[code] = value
        return cls({code: value for code, value in entries.items() if code not in collisions})

    def metadata(self) -> dict[str, Any]:
        return {code: dict(value) for code, value in self.references.items()}

    @classmethod
    def from_metadata(cls, value: Any) -> "EvidenceIndex":
        entries = {}
        if isinstance(value, dict):
            for code, raw in value.items():
                if not isinstance(code, str) or len(code) != 13 or not code.startswith("E"):
                    continue
                try:
                    ref = AssertionReference.model_validate(raw)
                except ValueError:
                    continue
                entries[code] = ref.model_dump(mode="json", exclude_none=True)
        return cls(entries)

    def with_results(self, messages: Iterable[Any], invocation_id: str | None) -> "EvidenceIndex":
        if not invocation_id:
            return self
        result = dict(self.references)
        for message in messages:
            if not isinstance(message, ToolMessage) or message.status != "success":
                continue
            marker = message.additional_kwargs.get("zeek_assertions")
            if isinstance(marker, dict) and marker.get("owner") == invocation_id:
                result.update(self.from_metadata(marker.get("references")).references)
        return EvidenceIndex(result)

    def _resolve(self, value: Any, processes: list[Any]) -> Any:
        if isinstance(value, str):
            return self.references.get(value, value)
        if not isinstance(value, dict) or not value.keys() <= {
            "process_id",
            "test_path",
            "test_name",
            "browser_step",
        }:
            return value
        # Never infer an observation from a process ID, a file alone, or a fuzzy name.
        if (
            not isinstance(value.get("test_name"), str)
            and type(value.get("browser_step")) is not int
        ):
            return value
        if "process_id" not in value and not processes:
            return value
        matches = [
            ref
            for ref in self.references.values()
            if (not processes or ref["process_id"] in processes)
            and all(
                key in ref and type(ref[key]) is type(item) and ref[key] == item
                for key, item in value.items()
            )
        ]
        return dict(matches[0]) if len(matches) == 1 else value

    def bind(self, candidate: Any) -> Any:
        """Fill indexes only. Never infer status, expected result, observation or oracle."""
        if not isinstance(candidate, dict) or not isinstance(
            candidate.get("acceptance_items"), list
        ):
            return candidate
        # An inspection-only report has no managed processes to enumerate. The
        # independent source-read gate still checks every claimed input. Do not
        # coerce omitted execution receipts or an explicitly malformed index.
        items = candidate["acceptance_items"]
        if (
            items
            and "process_ids" not in candidate
            and all(
                isinstance(item, dict)
                and item.get("evidence_kind") == "inspection"
                and item.get("scenario") is None
                and "assertions" not in item
                and item.get("process_ids", []) == []
                for item in items
            )
        ):
            return {**candidate, "process_ids": []}
        if not self.references:
            return candidate
        indexed = []
        claimed = []
        for item in candidate["acceptance_items"]:
            scenario = item.get("scenario") if isinstance(item, dict) else None
            # The correction channel accepts flat references and freezes them before
            # asking for missing scenario details. Resolve their wire form first.
            flat = isinstance(item, dict) and "scenario" not in item
            container = item if flat else scenario
            if not isinstance(container, dict):
                indexed.append(item)
                continue
            assertions = container.get("assertions")
            if not isinstance(assertions, list) or not assertions:
                indexed.append(item)
                continue
            stated = item.get("process_ids", candidate.get("process_ids", []))
            if not isinstance(stated, list):
                indexed.append(item)
                continue
            refs = [self._resolve(ref, stated) for ref in assertions]
            current = (
                {**item, "assertions": refs}
                if flat
                else {**item, "scenario": {**container, "assertions": refs}}
            )
            if all(ref in self.references.values() for ref in refs):
                identifiers = list(dict.fromkeys(ref["process_id"] for ref in refs))
                current.setdefault("process_ids", identifiers)
                claimed.extend(identifiers)
            indexed.append(current)
        result = {**candidate, "acceptance_items": indexed}
        if claimed:
            result.setdefault("process_ids", list(dict.fromkeys(claimed)))
        return result


def offer_evidence(
    context: str,
    receipts: dict[str, dict[str, Any]],
    snapshot: str,
    *,
    incremental: bool = False,
) -> str:
    """Freeze the selector map in the managed assignment, never in user or handoff prose."""
    from zeekagent.adapters.engines.langgraph.verification.verification_delta import (
        parse_review_context,
    )

    scope = parse_review_context(context)
    if not scope:
        return context
    index = EvidenceIndex.from_receipts(receipts, snapshot)
    if not index.references:
        return context
    encoded = canonical_json({**scope, "issued_evidence": index.metadata()})
    if incremental and len(encoded) <= 32768:
        from zeekagent.adapters.engines.langgraph.verification.incremental_evidence import (
            ReviewObservations,
        )

        previous = ReviewObservations.eligible(scope, index, snapshot)
        if previous.items:
            labels = previous.labels(scope["unchanged_acceptance_items"])
            with_refs = canonical_json(
                {**scope, "issued_evidence": index.metadata(), "review_refs": [*labels]}
            )
            if len(with_refs) <= 32768:
                return with_refs
    # Preserve the full receipt catalog when there is no space for optional aliases.
    return encoded if len(encoded) <= 32768 else context


def record_observation(message: ToolMessage, operation: Any, invocation: str) -> None:
    """Attach a selector to this real tool result, never parse conversational summaries."""
    if not operation or operation.status != "succeeded" or message.status != "success":
        return
    action = operation.normalized_action
    if action.get("tool") != "run_validation":
        return
    try:
        value = json.loads(message.text)
    except (TypeError, ValueError):
        return
    if not isinstance(value, dict) or value.get("invocation_id") != invocation:
        return
    pid = value.get("process_id")
    snapshot = action.get("snapshot_digest")
    if (
        not isinstance(pid, str)
        or not snapshot
        or value.get("validation_snapshot_digest") != snapshot
    ):
        return
    row = {
        **value,
        "snapshot_digest": snapshot,
        "closed_input_paths": action.get("closed_input_paths"),
        "capture_config_digest": action.get("capture_config_digest"),
    }
    index = EvidenceIndex.from_receipts({pid: row}, snapshot)
    if index.references:
        message.additional_kwargs["zeek_assertions"] = {
            "owner": invocation,
            "references": index.metadata(),
        }
        # Do not mutate the recorded process or provider-specific metadata.
        value["assertion_ids"] = {
            key: {k: v for k, v in ref.items() if k != "process_id"}
            for key, ref in index.references.items()
        }
        message.content = canonical_json(value)


def allow_assertion_ids(schema: dict[str, Any], *, fixed: EvidenceIndex | None = None) -> None:
    """Only shorten the wire reference. Persisted and validated reports keep full assertions."""
    report = schema["$defs"].get("VerificationReport", schema)
    if "process_ids" in report.get("required", []):
        report["required"].remove("process_ids")
        report["properties"]["process_ids"]["description"] += (
            " May be omitted for inspection-only reports without processes or when all processes "
            "are identified by issued assertion IDs."
        )
    definition = schema["$defs"]["BehaviorScenario"]["properties"]["assertions"]
    definition["items"] = {
        "anyOf": [
            definition["items"],
            {"type": "string", "enum": sorted(fixed.references)}
            if fixed and fixed.references
            else {"type": "string", "pattern": "^E[a-f0-9]{12}$"},
        ]
    }
    definition["description"] = (
        "Use full references or copy the matching E codes from issued_evidence or your own "
        "assertion_ids. Never infer proof from a code. Inspect the actual source and result. "
        "Cite only relevant checks; the service expands the IDs to the underlying assertions."
    )
