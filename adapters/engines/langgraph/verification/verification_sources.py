"""Carry the scoped original outcomes through native review and primary evidence admission."""

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from zeekagent.adapters.engines.langgraph.verification.verification_audits import (
    requires_audit_execution,
)
from zeekagent.adapters.storage.api.delivery_context import RunDeliveryQueries
from zeekagent.domain.acceptance_outcomes import AssignedOutcome, OutcomeRequirement
from zeekagent.domain.hyper_document_review import DocumentReview, document_review
from zeekagent.domain.runs import Run
from zeekagent.domain.verification import AcceptanceEvidence, VerificationReport, inspection_key

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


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


@dataclass(frozen=True, slots=True)
class ScopedDocumentReview:
    original: AssignedOutcome
    review: DocumentReview

    @property
    def criterion(self) -> str:
        return f"{self.original.criterion_id}\n{self.review.request}"

    def bind_report(self, report: VerificationReport) -> VerificationReport:
        matching = [
            row
            for row in report.acceptance_items
            if row.criterion_id in (None, self.original.criterion_id)
            and row.requirement == self.review.request
        ]
        if report.status == "passed" and (
            len(matching) != 1
            or len(report.acceptance_items) != 1
            or matching[0].evidence_kind != "inspection"
            or self.review.path not in matching[0].dependency_paths
        ):
            reason = f"Bind the requested scope to an actual inspection of {self.review.path}."
            return report.model_copy(
                update={"status": "blocked", "user_answer": None, "summary": reason}
            )
        return report.model_copy(
            update={
                "acceptance_items": [
                    row.model_copy(
                        update={
                            "requirement": self.original.label,
                            "criterion_id": self.original.criterion_id,
                        }
                    )
                    if row in matching
                    else row
                    for row in report.acceptance_items
                ]
            }
        )


def scoped_document_review(run: Run, sources: list[AssignedOutcome]) -> ScopedDocumentReview | None:
    limit = run.execution_limit
    if limit is None or limit.permission_level != "workspace_readonly" or len(sources) != 1:
        return None
    review = document_review(sources[0].text)
    return ScopedDocumentReview(sources[0], review) if review else None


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
    report: VerificationReport,
    sources: list[AssignedOutcome],
    inspections: dict[str, list[str]],
    *,
    missing_criteria: list[str] | None = None,
) -> VerificationReport:
    if report.status != "passed" or not sources:
        return report
    local_slots = {s.label: s.criterion_id for s in sources if s.work_item_id}
    if local_slots:
        unique = Counter(s.label for s in sources)
        report = report.model_copy(
            update={
                "acceptance_items": [
                    item.model_copy(update={"criterion_id": local_slots[item.requirement]})
                    if item.criterion_id is None
                    and item.requirement in local_slots
                    and unique[item.requirement] == 1
                    else item
                    for item in report.acceptance_items
                ]
            }
        )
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
    missing = []
    for source in sources:
        review = document_review(source.text)
        needs_receipt = requires_audit_execution(source.text)
        if not any(
            item.requirement == source.label
            and (not needs_receipt or (item.evidence_kind != "inspection" and item.process_ids))
            and (
                item.criterion_id == source.criterion_id
                or (counts[source.text] == 1 and item.requirement == source.text)
            )
            and (
                review is None
                or review.path
                in inspections.get(inspection_key(item.requirement, item.evidence), [])
            )
            for item in proven
        ):
            missing.append(source)
    if not missing:
        return report
    # The bounded display report can already be full. Retain all service gaps independently.
    if missing_criteria is not None:
        missing_criteria.extend(source.criterion_id for source in missing)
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
