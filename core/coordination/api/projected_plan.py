"""Project an initial conversation plan onto the already authorized workspace prose."""

from zeekagent.domain.hyper_delivery_scope import delivery_scope, is_delivery_rollup
from zeekagent.domain.hyper_planning import HyperPlanningOutput, HyperSourceAssignment
from zeekagent.domain.hyper_reporting import project_text
from zeekagent.domain.hyper_source_text import locate_source_quote


def rollup_ranges(original: str, work: str) -> list[tuple[int, int]]:
    if original == work:
        return []
    spans = delivery_scope(original)
    # Other projections may contain private instructions and still need a fresh plan.
    if project_text(original, [(left, right) for left, right, _ in spans]) != work:
        return []
    return [(left, right) for left, right, deliverable in spans if deliverable]


def workspace_rollup_plan(
    plan: HyperPlanningOutput, original: str, work: str, rollups: list[tuple[int, int]]
) -> HyperPlanningOutput | None:
    """Remove only a terminal, unaddressed summary with its own exact source and no local duties."""
    removed: set[int] = set()
    kept: list[HyperSourceAssignment] = []
    for claim in plan.source_assignments or []:
        if claim.input_revision != 1:
            return None
        try:
            left, right = locate_source_quote(original, claim.quote, claim.occurrence)
        except ValueError:
            return None
        if original[left:right] == work[left:right]:
            kept.append(claim)
            continue
        owner = claim.owner_index
        if (
            owner is None
            or owner >= len(plan.proposals)
            or claim.participant_indices != [owner]
            or not any(start <= left < right <= end for start, end in rollups)
            or not is_delivery_rollup(claim.quote)
            or plan.proposals[owner].workspace_reference
            or not is_delivery_rollup(plan.proposals[owner].outcome)
        ):
            return None
        removed.add(owner)
    if not removed:
        # An unbound summary without a matching original claim has no dispatch authority.
        return (
            None
            if any(
                not p.workspace_reference and is_delivery_rollup(p.outcome) for p in plan.proposals
            )
            else plan
        )
    positions = {
        i: n for n, i in enumerate(i for i in range(len(plan.proposals)) if i not in removed)
    }
    if not positions or any(
        (c.owner_index is not None and c.owner_index not in positions)
        or any(i not in positions for i in c.participant_indices)
        for c in kept
    ):
        return None
    edges = []
    for edge in plan.dependencies:
        if edge.upstream_index not in positions:
            return None
        if edge.downstream_index in removed:
            continue
        if edge.downstream_index not in positions:
            return None
        edges.append(
            edge.model_copy(
                update={
                    "upstream_index": positions[edge.upstream_index],
                    "downstream_index": positions[edge.downstream_index],
                }
            )
        )
    return plan.model_copy(
        update={
            "proposals": [plan.proposals[i] for i in positions],
            "dependencies": edges,
            "source_assignments": [
                claim.model_copy(
                    update={
                        "owner_index": positions[claim.owner_index]
                        if claim.owner_index is not None
                        else None,
                        "participant_indices": [positions[i] for i in claim.participant_indices],
                    }
                )
                for claim in kept
            ],
        }
    )
