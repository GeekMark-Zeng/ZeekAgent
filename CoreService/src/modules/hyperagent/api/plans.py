"""Validate the complete responsibility graph before recording any part of a decision."""

from zeekagent.domain.hyper_document_review import document_review
from zeekagent.domain.hyper_optional import optional_ranges
from zeekagent.domain.hyper_plan_graph import invalid_plan as invalid_plan
from zeekagent.domain.hyper_plan_graph import validate_dependencies
from zeekagent.domain.hyper_planning import (
    HyperPlanningOutput,
    HyperProposal,
    HyperSourceAssignment,
)
from zeekagent.domain.hyper_reference_data import outcome_passages, within
from zeekagent.domain.hyper_source_text import addressed_ranges, source_passages
from zeekagent.domain.workspace_profile import label_key


def validate_plan(plan: HyperPlanningOutput) -> None:
    if not plan.summary.strip() or any(not proposal.outcome.strip() for proposal in plan.proposals):
        raise invalid_plan("invalid_planning_response")
    validate_dependencies(len(plan.proposals), plan.dependencies)


def invalid_participant_rows(plan: HyperPlanningOutput) -> list[int]:
    invalid = []
    for index, claim in enumerate(plan.source_assignments or []):
        indices = set(claim.participant_indices)
        if (
            len(indices) != len(claim.participant_indices)
            or any(index >= len(plan.proposals) for index in indices)
            or (claim.owner_index is not None and claim.owner_index not in indices)
        ):
            invalid.append(index)
    return invalid


def validate_source_quotes(plan: HyperPlanningOutput, originals: dict[int, str]) -> None:
    grouped: dict[int, list[HyperSourceAssignment]] = {}
    for claim in plan.source_assignments or []:
        if claim.input_revision not in originals:
            raise invalid_plan("source_input_missing")
        grouped.setdefault(claim.input_revision, []).append(claim)
    for revision, claims in grouped.items():
        try:
            source_passages(originals[revision], claims)
        except ValueError as error:
            raise invalid_plan(str(error)) from error


def validate_source_assignments(plan: HyperPlanningOutput, originals: dict[int, str]) -> None:
    if invalid_participant_rows(plan):
        raise invalid_plan("invalid_source_participants")
    validate_source_quotes(plan, originals)


def document_review_plan(plan: HyperPlanningOutput, text: str) -> HyperPlanningOutput:
    review = document_review(text)
    if review is None:
        return plan
    # A checklist drawn from one explicitly named document is one deliverable. Local
    # scheduling does not need file transfers or a second workspace to assemble its answers.
    return plan.model_copy(
        update={
            "proposals": [
                HyperProposal(outcome=text.strip(), workspace_reference=review.workspace)
            ],
            "dependencies": [],
            "source_assignments": [
                HyperSourceAssignment(
                    input_revision=1, quote=text.strip(), owner_index=0, participant_indices=[0]
                )
            ],
        }
    )


def bind_sole_source_owners(plan: HyperPlanningOutput) -> HyperPlanningOutput:
    if plan.source_assignments is None:
        return plan
    return plan.model_copy(
        update={
            "source_assignments": [
                claim.model_copy(update={"owner_index": claim.participant_indices[0]})
                if claim.owner_index is None and len(claim.participant_indices) == 1
                else claim
                for claim in plan.source_assignments
            ]
        }
    )


def require_single_receiver_coverage(plan: HyperPlanningOutput, original: str) -> None:
    """Keep a fresh single-receiver plan from dispatching with an unresolved obligation."""
    if len(plan.proposals) != 1 or plan.source_assignments is None:
        return
    workspace = plan.proposals[0].workspace_reference
    if not workspace:
        return
    # Explicitly addressed work may start while directives reserved for coordination or
    # another recipient remain pending. Only its original addressed scope may be dispatched.
    reference = label_key(workspace.replace("\\", "/"))
    scoped = [
        (start, end)
        for start, end, target in addressed_ranges(original, single_sentence=True)
        if label_key(target.replace("\\", "/")) == reference
    ]
    optional = optional_ranges(original)
    boundaries = {point for span in [*scoped, *optional] for point in span}
    if any(
        (claim is None or claim.owner_index is None)
        and (not scoped or within(scoped, start, end))
        and not within(optional, start, end)
        for start, end, claim in outcome_passages(original, plan.source_assignments, boundaries)
    ):
        raise invalid_plan("source_acceptance_owner_missing")
