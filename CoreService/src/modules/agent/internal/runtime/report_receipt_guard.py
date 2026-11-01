"""Check citation availability without replacing the authoritative evidence admission gate."""

import json
from collections.abc import Awaitable, Callable
from typing import Any

from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.runtime.report_citation_patch import apply_citation_patch

ReceiptLookup = Callable[[frozenset[str]], Awaitable[frozenset[str]]]


def report_facts(report: VerificationReport) -> dict[str, Any]:
    facts = report.model_dump(mode="json")
    facts.pop("process_ids", None)
    for item in facts.get("acceptance_items", []):
        item.pop("process_ids", None)
    return facts


class ReportReceiptGuard:
    def __init__(self, lookup: ReceiptLookup) -> None:
        self._lookup = lookup
        self._facts: dict[str, Any] | None = None
        self._known: frozenset[str] = frozenset()
        self._item_references: tuple[frozenset[str], ...] = ()
        self._original: VerificationReport | None = None
        self._unavailable: frozenset[str] = frozenset()

    @property
    def repairing(self) -> bool:
        return self._facts is not None

    def patch(self, candidate: Any) -> VerificationReport:
        if self._original is None:
            raise ValueError("No citation repair is pending.")
        return apply_citation_patch(self._original, self._unavailable, candidate)

    def patch_context(self) -> dict[str, Any]:
        assert self._original is not None
        return {
            "unavailable_ids": sorted(self._unavailable),
            "available_ids": sorted(self._known),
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

    async def check(self, report: VerificationReport) -> str | None:
        identifiers = frozenset(report.process_ids)
        if self._facts is not None:
            if report_facts(report) != self._facts:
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
        # Availability is only a spelling/scope hint. Ownership, generation, input snapshots,
        # environment and command results are still admitted by the final execution gate.
        available = (await self._lookup(identifiers)) & identifiers if identifiers else frozenset()
        unknown = identifiers - available
        if not unknown:
            return None
        if self._facts is None:
            self._original = report.model_copy(deep=True)
            self._unavailable = unknown
            self._facts = report_facts(report)
            self._known = available
            self._item_references = tuple(
                frozenset(item.process_ids) & available for item in report.acceptance_items
            )
        return (
            "Unavailable receipt IDs in this session: "
            + json.dumps(sorted(unknown)[:8])
            + ". Correct only these citations using the already observed receipts; do not invent "
            "evidence, change other report facts or rerun tools. Preserve available IDs and their "
            "acceptance-item attribution."
        )
