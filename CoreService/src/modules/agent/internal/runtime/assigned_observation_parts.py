"""Bind an original assignment to complete, unchanged excerpts from this review."""

from typing import Annotated, Any

from pydantic import Field, JsonValue

from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.models import StrictModel
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.verification import AcceptanceEvidence, VerificationReport
from zeekagent.modules.agent.internal.runtime.behavior_coverage import assertion_identity
from zeekagent.modules.agent.internal.runtime.evidence_index import EvidenceIndex


class ObservedPart(StrictModel):
    source_quote: Annotated[str, Field(min_length=1, max_length=2048)]
    evidence_ref: Annotated[str, Field(pattern=r"^observation:[1-9][0-9]{0,1}$")]
    evidence_quote: Annotated[str, Field(min_length=1, max_length=4096)] | None = Field(
        default=None,
        description="Omit to use the complete exact observation identified by evidence_ref. "
        "If present, this must be a verbatim excerpt of that observation.",
    )


def assigned_review_context(
    context: str, retained: dict[str, Any], sources: list[AssignedOutcome]
) -> str:
    identifiers: list[JsonValue] = [
        source.criterion_id
        for source in sources
        if (source.local_text or source.text) == source.label
    ]
    if not identifiers or not retained:
        return context
    tagged = canonical_json({**retained, "assigned_original_ids": identifiers})
    return tagged if len(tagged) <= 32768 else context


def combine_observations(
    criterion_id: str,
    requirement: str,
    parts: list[ObservedPart],
    observed: list[AcceptanceEvidence],
) -> AcceptanceEvidence:
    remainder = requirement.lstrip()
    sources: dict[int, AcceptanceEvidence] = {}
    evidence = []
    for part in parts:
        quote = part.source_quote.strip()
        index = int(part.evidence_ref.split(":")[1]) - 1
        if not any(char.isalnum() for char in quote) or not remainder.startswith(quote):
            raise ValueError("Quote every part of the assigned source in its original order.")
        if index >= len(observed):
            raise ValueError("Use an observation from this report.")
        item = observed[index]
        excerpt = item.evidence if part.evidence_quote is None else part.evidence_quote.strip()
        if item.obligation_id or not excerpt or excerpt not in item.evidence:
            raise ValueError("Quote unchanged evidence from the selected observation.")
        if item.status == "passed" and not (
            item.dependency_paths if item.evidence_kind == "inspection" else item.process_ids
        ):
            raise ValueError("A passing observation requires its own source or execution receipt.")
        remainder = remainder[len(quote) :].lstrip()
        sources[index] = item
        evidence.append(f"{part.evidence_ref} · {excerpt}")
    if remainder or len(sources) < 2:
        raise ValueError("Cover the entire original with at least two distinct observations.")
    statuses = {item.status for item in sources.values()}
    processes = sorted({pid for item in sources.values() for pid in item.process_ids})
    if not processes:
        raise ValueError("A composed development result requires executed evidence.")
    return AcceptanceEvidence(
        criterion_id=criterion_id,
        requirement=requirement,
        status="failed"
        if "failed" in statuses
        else "blocked"
        if "blocked" in statuses
        else "passed",
        evidence="\n".join(dict.fromkeys(evidence)),
        dependency_paths=sorted(
            {path for item in sources.values() for path in item.dependency_paths}
        ),
        process_ids=processes,
    )


def exact_assignment(
    report: VerificationReport,
    criterion_id: str,
    original: str,
    minimums: dict[str, int],
    issued: EvidenceIndex,
) -> AcceptanceEvidence | None:
    """Compose only a unique, verbatim sequence of frozen, independently cited outcomes."""
    items = report.acceptance_items
    if len(items) >= 64 or len(minimums) < 2 or criterion_id in minimums:
        return None
    remaining = original.strip()
    parts: list[ObservedPart] = []
    used: set[int] = set()
    seen: set[tuple[Any, ...]] = set()
    issued_refs = {canonical_json(ref) for ref in issued.references.values()}
    while remaining:
        matches = [
            (i, item)
            for i, item in enumerate(items)
            if item.criterion_id in minimums and remaining.startswith(item.requirement)
        ]
        if len(matches) != 1:
            return None
        i, item = matches[0]
        if (
            i in used
            or not item.criterion_id
            or item.obligation_id
            or item.coverage_id
            or item.evidence_kind != "execution"
            or not item.scenario
        ):
            return None
        refs = item.scenario.assertions
        identities = {assertion_identity(ref) for ref in refs}
        if (
            len(identities) < minimums[item.criterion_id]
            or len(identities) != len(refs)
            or seen.intersection(identities)
            or set(item.process_ids) != {ref.process_id for ref in refs}
            or any(
                canonical_json(ref.model_dump(mode="json", exclude_none=True)) not in issued_refs
                or (ref.test_path and ref.test_path not in item.dependency_paths)
                for ref in refs
            )
        ):
            return None
        used.add(i)
        seen.update(identities)
        parts.append(
            ObservedPart(source_quote=item.requirement, evidence_ref=f"observation:{i + 1}")
        )
        rest = remaining[len(item.requirement) :]
        if (
            rest
            and item.requirement[-1] not in ".!?;\u3002\uff01\uff1f\uff1b"
            and not rest.startswith(("\n", "\r"))
        ):
            return None
        remaining = rest.lstrip()
    try:
        return combine_observations(criterion_id, original, parts, items)
    except ValueError:
        # An oversized aggregate or incomplete source requires an explicit, scoped binding.
        return None
