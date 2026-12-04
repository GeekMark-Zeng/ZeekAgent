"""Bind exact named paragraphs to the acceptance owners chosen by the user."""

from zeekagent.domain.hyper_batch_orders import batch_sections, explicit_batch_order
from zeekagent.domain.hyper_plan_graph import invalid_plan
from zeekagent.domain.hyper_planning import HyperPlanningOutput, HyperSourceAssignment
from zeekagent.domain.hyper_source_text import locate_source_quote


def bind_batch_sources(plan: HyperPlanningOutput, original: str, work: str) -> HyperPlanningOutput:
    header = explicit_batch_order(original)
    if not header or plan.dependencies:
        return plan
    sections = batch_sections(original)
    names = [(p.workspace_reference or "").strip().casefold() for p in plan.proposals]
    if len(names) != len(sections) or set(names) != set(sections) or len(sections) < 2:
        return plan
    if header not in work or any(work.count(section) != 1 for section in sections.values()):
        return plan
    owners = {sections[name]: index for index, name in enumerate(names)}
    retained = []
    for claim in plan.source_assignments or []:
        try:
            start, end = locate_source_quote(original, claim.quote, claim.occurrence)
        except ValueError as error:
            raise invalid_plan(str(error)) from error
        if work[start:end] != original[start:end]:
            # Only the reporting projection can decide whether this is a coordinator obligation.
            retained.append(claim)
            continue
        if claim.quote == header:
            continue
        matches = [
            owner
            for section, owner in owners.items()
            if (left := original.index(section)) <= start < end <= left + len(section)
        ]
        if not matches:
            retained.append(claim)
        elif claim.owner_index not in (None, matches[0]) or set(claim.participant_indices) - {
            matches[0]
        }:
            raise invalid_plan("invalid_source_participants")
    # This path is called only for the single original input. Names, location and evidence
    # ownership come from that input; a model's revision number grants no authority.
    for quote, owner in owners.items():
        retained.append(
            HyperSourceAssignment(
                input_revision=1, quote=quote, owner_index=owner, participant_indices=[owner]
            )
        )
        retained.append(
            HyperSourceAssignment(
                input_revision=1, quote=header, owner_index=owner, participant_indices=[owner]
            )
        )
    return plan.model_copy(update={"source_assignments": retained})
