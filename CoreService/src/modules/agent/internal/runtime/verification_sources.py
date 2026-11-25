"""Carry the scoped original outcomes through native review and primary evidence admission."""

from collections import Counter
from typing import TYPE_CHECKING, Any

from zeekagent.domain.acceptance_outcomes import AssignedOutcome, OutcomeRequirement
from zeekagent.domain.verification import AcceptanceEvidence, VerificationReport, inspection_key
from zeekagent.modules.storage.api.delivery_context import RunDeliveryQueries

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware


async def assigned_sources(parent: "FileToolMiddleware") -> list[AssignedOutcome]:
    run = parent.run
    limit = getattr(run, "execution_limit", None)
    if (
        not limit
        or not limit.source_passages_verified
        or parent.configuration.execution_scope_id not in (None, run.id)
    ):
        return []
    return await RunDeliveryQueries(parent.journal.database).assigned_outcomes(run)


def source_review(name: str, checks: list[dict[str, Any]]) -> bool:
    reviews = [
        c["name"]
        for c in checks
        if c.get("enabled", True)
        and c.get("required", True)
        and c.get("executor", "worker") == "worker"
        and c.get("stage") == "review"
    ]
    return bool(reviews) and name == ("acceptance" if "acceptance" in reviews else reviews[0])


def review_criteria(
    criteria: list[str], outcomes: list[OutcomeRequirement], assigned: list[AssignedOutcome]
) -> list[str]:
    native = [f"{item.id}\n{item.requirement}" for item in outcomes]
    if not assigned:
        return [*criteria, *native]
    native_labels = {item.requirement for item in outcomes}
    original_labels = Counter(source.label for source in assigned)
    originals = {f"{source.criterion_id}\n{source.label}": source for source in assigned}
    # A unique verbatim native criterion is already an admissible source observation.
    frozen = [
        value
        for value, source in originals.items()
        if source.label not in native_labels or original_labels[source.label] != 1
    ]
    other = [value for value in criteria if value not in originals]
    # Keep every pre-existing native criterion. Additional originals are still checked against
    # the full report by the host, including when a task contract has no more reference slots.
    room = max(0, 64 - len(other) - len(native))
    return [*other, *frozen[:room], *native]


def require_source_evidence(
    report: VerificationReport, sources: list[AssignedOutcome], inspections: dict[str, list[str]]
) -> VerificationReport:
    if report.status != "passed" or not sources:
        return report
    counts = Counter(source.text for source in sources)
    proven = [
        item
        for item in report.acceptance_items
        if item.status == "passed"
        and (
            item.process_ids
            or (
                item.evidence_kind == "inspection"
                and inspections.get(inspection_key(item.requirement, item.evidence))
            )
        )
    ]
    labels = {item.requirement for item in proven}
    bindings = {(item.criterion_id, item.requirement) for item in proven}
    missing = [
        s
        for s in sources
        if (s.criterion_id, s.label) not in bindings
        and not (counts[s.text] == 1 and s.text in labels)
    ]
    if not missing:
        return report
    reason = "Current evidence has not been bound to the assigned original outcome."
    items = list(report.acceptance_items)
    for s in missing[: max(0, 64 - len(items))]:
        items.append(
            AcceptanceEvidence(
                criterion_id=s.criterion_id,
                requirement=s.label,
                status="blocked",
                evidence=reason,
                dependency_paths=[],
                process_ids=[],
            )
        )
    return report.model_copy(
        update={
            "status": "blocked",
            "user_answer": None,
            "acceptance_items": items,
            "summary": (
                reason + " " + " | ".join(s.label for s in missing) + "\n" + report.summary
            )[:32768],
        }
    )
