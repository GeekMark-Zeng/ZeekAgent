"""Identify the retained requirements for ordinary main-agent closure."""

from collections import Counter
from collections.abc import Sequence
from typing import Any

from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    DATA_REQUIREMENTS,
    GOAL_COMPOSITION,
)
from zeekagent.modules.agent.internal.verification.outcome_coverage import required_outcomes

CONTRACTS: dict[str, str] = {
    item.id: item.requirement for item in (*DATA_REQUIREMENTS, GOAL_COMPOSITION)
}


def requirement_text(item: dict[str, Any]) -> str:
    coverage = item.get("coverage_id")
    text: str = item["requirement"]
    return CONTRACTS.get(coverage, text) if isinstance(coverage, str) else text


def primary_requirements(reports: dict[str, Any]) -> dict[str, str]:
    # Coverage IDs identify service-defined contracts, not each reviewer's paraphrase.
    # Historical findings remain in the reports; distinct product requirements remain
    # distinct even if an untrusted report reused their criterion ID.
    texts = dict.fromkeys(
        requirement_text(item)
        for entry in reports.values()
        for item in entry.get("report", {}).get("acceptance_items", [])
        if item.get("required", True)
    )
    return {"criterion:" + content_digest(text)[7:]: text for text in texts}


def closure_requirements(
    reports: dict[str, Any],
    checks: list[dict[str, Any]],
    sources: Sequence[AssignedOutcome] = (),
) -> dict[str, str]:
    frozen = required_outcomes(checks)
    labels = Counter(source.label for source in sources)
    # Match the independent contract. A text-only history key must never replace the
    # identity of a source passage or collapse two distinct assignments with equal text.
    assigned = {
        source.criterion_id: source.label
        for source in sources
        if source.label not in frozen.values()
        or source.text != source.label
        or labels[source.label] > 1
    }
    frozen_texts = set(frozen.values()) | set(assigned.values())
    historical = {
        key: text for key, text in primary_requirements(reports).items() if text not in frozen_texts
    }
    return {**historical, **assigned, **frozen}


def missing_primary_requirements(report: VerificationReport, reports: dict[str, Any]) -> list[str]:
    supplied = {
        " ".join(requirement_text(item.model_dump(mode="json")).casefold().split())
        for item in report.acceptance_items
    }
    return [
        text
        for text in primary_requirements(reports).values()
        if " ".join(text.casefold().split()) not in supplied
    ]
