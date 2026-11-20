"""Validate the complete responsibility graph before recording any part of a decision."""

from collections import deque

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_planning import HyperPlanningOutput


def invalid_plan(reason: str) -> ServiceError:
    return ServiceError(
        ErrorCode.INVALID_REQUEST,
        "The proposed work plan is invalid.",
        422,
        details={"reason": reason},
    )


def validate_plan(plan: HyperPlanningOutput) -> None:
    if not plan.summary.strip() or any(not proposal.outcome.strip() for proposal in plan.proposals):
        raise invalid_plan("invalid_planning_response")
    size = len(plan.proposals)
    remaining = [0] * size
    successors: list[list[int]] = [[] for _ in range(size)]
    seen: set[tuple[int, int, str]] = set()
    for edge in plan.dependencies:
        producer, consumer, expected = (
            edge.upstream_index,
            edge.downstream_index,
            edge.required_result.strip(),
        )
        if producer >= size or consumer >= size:
            raise invalid_plan("dependency_target_missing")
        if not expected:
            raise invalid_plan("dependency_result_missing")
        key = (producer, consumer, expected)
        if key in seen:
            raise invalid_plan("duplicate_dependency")
        seen.add(key)
        successors[producer].append(consumer)
        remaining[consumer] += 1
    ready = deque(index for index, count in enumerate(remaining) if not count)
    visited = 0
    while ready:
        visited += 1
        for downstream in successors[ready.popleft()]:
            remaining[downstream] -= 1
            if remaining[downstream] == 0:
                ready.append(downstream)
    if visited != size:
        raise invalid_plan("dependency_cycle")
