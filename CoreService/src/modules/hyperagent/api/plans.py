"""Validate the complete responsibility graph before recording any part of a decision."""

from zeekagent.domain.hyper_plan_graph import invalid_plan as invalid_plan
from zeekagent.domain.hyper_plan_graph import validate_dependencies
from zeekagent.domain.hyper_planning import HyperPlanningOutput, HyperSourceAssignment
from zeekagent.domain.hyper_source_text import source_passages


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
