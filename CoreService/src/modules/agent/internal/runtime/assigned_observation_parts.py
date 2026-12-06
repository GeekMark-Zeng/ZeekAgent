"""Bind an original assignment to complete, unchanged excerpts from this review."""

from typing import Annotated, Any

from pydantic import Field, JsonValue

from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.models import StrictModel
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.verification import AcceptanceEvidence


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
