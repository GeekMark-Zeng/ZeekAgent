"""Validate the complete responsibility graph before recording any part of a decision."""

from zeekagent.domain.hyper_document_review import document_review
from zeekagent.domain.hyper_drafts import CurrentPlan
from zeekagent.domain.hyper_independent_checks import IndependentCheck, require_named_receivers
from zeekagent.domain.hyper_optional import optional_ranges
from zeekagent.domain.hyper_plan_graph import invalid_plan as invalid_plan
from zeekagent.domain.hyper_plan_graph import validate_dependencies
from zeekagent.domain.hyper_planning import (
    HyperPlanningOutput,
    HyperProposal,
    HyperSourceAssignment,
)
from zeekagent.domain.hyper_reference_data import outcome_passages, within
from zeekagent.domain.hyper_source_text import (
    addressed_ranges,
    audit_workspace,
    prose_sentences,
    source_passages,
)
from zeekagent.domain.workspace_profile import label_key
from zeekagent.modules.hyperagent.api.targets import WorkspaceTargetSelection


def validate_plan(plan: HyperPlanningOutput | CurrentPlan) -> None:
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
    policy = WorkspaceTargetSelection()
    for claim in plan.source_assignments or []:
        if claim.input_revision not in originals:
            raise invalid_plan("source_input_missing")
        grouped.setdefault(claim.input_revision, []).append(claim)
    for revision, claims in grouped.items():
        try:
            for _, _, passage in source_passages(originals[revision], claims):
                if isinstance(passage, IndependentCheck):
                    require_named_receivers(
                        passage,
                        claims,
                        plan.proposals,
                        lambda name, text: policy.mentioned(name, text, identity=True, alias=True),
                    )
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


def bind_addressed_audits(plan: HyperPlanningOutput, work: str) -> HyperPlanningOutput:
    """Bind a fresh one-to-one batch from original addresses, independent of proposal order."""
    if len(plan.proposals) < 2 or plan.dependencies:
        return plan
    targets = {
        p.workspace_reference.replace("\\", "/"): i
        for i, p in enumerate(plan.proposals)
        if p.workspace_reference
    }
    lines = [line.strip() for line in work.splitlines() if line.strip()]
    if len(lines) != len(targets) or len(targets) != len(plan.proposals):
        return plan
    # A partial sentence, quoted example, or combined instruction is not a grant.
    sentences = {work[a:b].strip() for a, _, b in prose_sentences(work)}
    claims = {c.quote: c for c in plan.source_assignments or []}
    if not set(lines) <= sentences or not claims.keys() <= set(lines):
        return plan
    owners = set()
    assignments = []
    for line in lines:
        target = audit_workspace(line)
        if target is None or target not in targets or work.count(line) != 1:
            return plan
        owner = targets[target]
        if owner in owners:
            return plan
        owners.add(owner)
        existing = claims.get(line)
        if existing and (
            existing.input_revision != 1
            or existing.owner_index not in (None, owner)
            or set(existing.participant_indices) - {owner}
        ):
            return plan
        assignments.append(
            existing.model_copy(update={"owner_index": owner, "participant_indices": [owner]})
            if existing
            else HyperSourceAssignment(
                input_revision=1, quote=line, owner_index=owner, participant_indices=[owner]
            )
        )
    return plan.model_copy(update={"source_assignments": assignments})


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
