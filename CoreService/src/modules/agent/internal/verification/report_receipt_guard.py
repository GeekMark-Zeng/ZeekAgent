"""Check citation availability without replacing the authoritative evidence admission gate."""

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.verification.report_citation_patch import (
    ReceiptCitationPatch,
    apply_citation_patch,
)
from zeekagent.modules.agent.internal.verification.report_local_references import LocalReferences

ReceiptLookup = Callable[[frozenset[str], bool], Awaitable[frozenset[str]]]
PROCESS_ID = re.compile(r"(?<![\w])process_[0-9a-f]{32}(?![\w])")
PROCESS_PREFIX_LENGTH = len("process_") + 16


def report_facts(report: VerificationReport) -> dict[str, Any]:
    facts = report.model_dump(mode="json")
    facts.pop("process_ids", None)
    for item in facts.get("acceptance_items", []):
        item.pop("process_ids", None)
        for assertion in item.get("scenario", {}).get("assertions", []):
            assertion.pop("process_id", None)
    return facts


def assertion_receipts(report: VerificationReport) -> list[str]:
    return [
        ref.process_id
        for item in report.acceptance_items
        if item.scenario is not None
        for ref in item.scenario.assertions
    ]


class ReportReceiptGuard:
    def __init__(self, lookup: ReceiptLookup) -> None:
        self._lookup = lookup
        self._facts: dict[str, Any] | None = None
        self._known: frozenset[str] = frozenset()
        self._item_references: tuple[frozenset[str], ...] = ()
        self._original: VerificationReport | None = None
        self._patched: VerificationReport | None = None
        self._unavailable: frozenset[str] = frozenset()
        self._references = LocalReferences("receipt", ())

    @property
    def repairing(self) -> bool:
        return self._facts is not None

    def patch(self, candidate: Any) -> VerificationReport:
        if self._original is None:
            raise ValueError("No citation repair is pending.")
        patch = ReceiptCitationPatch.model_validate(candidate).model_dump(mode="json")
        for replacement in patch["replacements"]:
            replacement["unavailable_id"] = self._references.resolve(replacement["unavailable_id"])
            replacement["process_ids"] = [
                self._references.resolve(value) for value in replacement["process_ids"]
            ]
        report = apply_citation_patch(self._original, self._unavailable, patch)
        # Only the service-owned patch may downgrade a claim after removing evidence.
        # Keep the original report available and freeze the exact conservative result.
        self._patched = report.model_copy(deep=True)
        return report

    def restore_stated_receipts(self) -> VerificationReport | None:
        original = self._original
        if original is None or self._patched is not None:
            return None
        replacements = []
        for identifier in sorted(self._unavailable):
            if PROCESS_ID.fullmatch(identifier) is None:
                return None
            # Recover a miscopied suffix only when each affected observation already states
            # the same full, available receipt. Never search for an approximate DB identity.
            prefix = identifier[:PROCESS_PREFIX_LENGTH]
            known = {key for key in self._known if key.startswith(prefix)}
            matches = [
                known.intersection(PROCESS_ID.findall(item.evidence))
                for item in original.acceptance_items
                if identifier in item.process_ids
            ]
            if not matches or len(matches[0]) != 1 or any(row != matches[0] for row in matches):
                return None
            replacements.append({"unavailable_id": identifier, "process_ids": sorted(matches[0])})
        restored = apply_citation_patch(original, self._unavailable, {"replacements": replacements})
        self._facts = None
        self._original = None
        return restored

    def patch_context(self) -> dict[str, Any]:
        assert self._original is not None
        return {
            "unavailable_ids": sorted(self._unavailable),
            "available_ids": sorted(self._known),
            "references": self._references.references,
            "unavailable_references": [
                self._references.short(key) for key in sorted(self._unavailable)
            ],
            "available_references": [self._references.short(key) for key in sorted(self._known)],
            "summary": self._original.summary,
            "reference_sites": [
                {
                    "requirement": item.requirement,
                    "evidence": item.evidence,
                    "process_ids": item.process_ids,
                }
                for item in self._original.acceptance_items
                if self._unavailable.intersection(item.process_ids)
            ],
        }

    def incomplete(self) -> VerificationReport | None:
        original = self._original
        if original is None or not self._unavailable:
            return None
        # Prune only IDs already rejected by the scoped receipt lookup. No substitute or
        # assertion is invented; even a formerly passing affected item stays unverified.
        result = apply_citation_patch(
            original,
            self._unavailable,
            {
                "replacements": [
                    {"unavailable_id": key, "process_ids": []} for key in sorted(self._unavailable)
                ]
            },
        )
        value = result.model_dump(mode="json")
        value.update(
            status="failed" if original.status == "failed" else "blocked",
            user_answer=None,
            summary=(
                original.summary + "\nUnresolved receipts were excluded; the affected "
                "observations were not accepted as passing evidence."
            )[:32768],
        )
        for before, item in zip(
            original.acceptance_items, value.get("acceptance_items", []), strict=True
        ):
            if self._unavailable.intersection(before.process_ids) and item["status"] != "failed":
                item["status"] = "blocked"
        return VerificationReport.model_validate(value)

    async def check(self, report: VerificationReport) -> str | None:
        identifiers = frozenset(report.process_ids)
        if self._facts is not None:
            expected = report_facts(self._patched) if self._patched is not None else self._facts
            if report_facts(report) != expected:
                return (
                    "Citation correction must preserve every recorded fact, including the verdict, "
                    "summary, findings, paths, user_answer and each acceptance requirement. "
                    "Only unavailable process_ids may change."
                )
            if not self._known.issubset(identifiers) or any(
                not known.issubset(item.process_ids)
                for known, item in zip(self._item_references, report.acceptance_items, strict=True)
            ):
                return "Citation correction cannot remove or move an available evidence reference."
            reference_report = self._patched or self._original
            if reference_report is not None and any(
                before in self._known and before != after
                for before, after in zip(
                    assertion_receipts(reference_report), assertion_receipts(report), strict=True
                )
            ):
                return "Citation correction cannot reassign an available assertion reference."
            original = self._original
            if (
                original is not None
                and report.status == "passed"
                and (
                    (original.process_ids and not identifiers)
                    or any(
                        before.process_ids and not after.process_ids
                        for before, after in zip(
                            original.acceptance_items, report.acceptance_items, strict=True
                        )
                    )
                )
            ):
                return (
                    "A passing claim cannot remove its only execution evidence. "
                    "Cite its verified replacement."
                )
        # Ownership, snapshot, environment and behavior coverage still require final admission.
        passing = report.status == "passed"
        available = (
            (await self._lookup(identifiers, passing)) & identifiers if identifiers else frozenset()
        )
        unknown = identifiers - available
        if not unknown:
            return None
        if self._facts is None:
            self._original = report.model_copy(deep=True)
            self._unavailable = unknown
            self._facts = report_facts(report)
            self._known = available
            self._references = LocalReferences("receipt", identifiers)
            self._item_references = tuple(
                frozenset(item.process_ids) & available for item in report.acceptance_items
            )
        return (
            (
                "Unavailable or unsuccessful receipts for a passing claim: "
                if passing
                else "Unavailable receipt IDs in this session: "
            )
            + json.dumps(sorted(unknown)[:8])
            + ". Correct only superseded probes or mistaken references using observed evidence "
            "for that same outcome. Do not omit a real unresolved failure. Preserve the facts, "
            "available IDs and their acceptance-item attribution; do not rerun tools."
        )
