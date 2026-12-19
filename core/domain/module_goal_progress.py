"""Compare required module outcomes independently of changing snapshots or wording."""

from typing import Literal

from zeekagent.domain.module_pipeline_state import ModulePipelineState
from zeekagent.domain.serialization import content_digest


def goal_repair_progress(
    state: ModulePipelineState,
) -> tuple[list[str], Literal["continue", "adjust", "stop"]]:
    remaining = []
    for scope in state.plan.scopes:
        if not scope.check.enabled or not scope.check.required:
            continue
        record = state.checks.get(scope.id)
        if record is None or record.report is None:
            continue
        if record.status in {"queued", "stale"}:
            return [], "continue"
        report = record.report
        if report.status not in {"failed", "blocked"}:
            continue
        for item in report.acceptance_items:
            if item.status != "passed":
                identity = item.criterion_id or content_digest(
                    " ".join(item.requirement.casefold().split())
                )
                remaining.append(scope.id + ":" + identity)
        if not report.acceptance_items:
            remaining.append(scope.id + ":unitemized")
    remaining = sorted(set(remaining))
    previous: set[str] | None = None
    stalled, adjusted = 0, False
    for batch in state.repair_batches:
        if batch.remaining_criteria is None:
            continue
        current = set(batch.remaining_criteria)
        if previous is not None:
            if current < previous:
                stalled, adjusted = 0, False
            else:
                stalled += 1
        adjusted = adjusted or batch.strategy_adjustment
        previous = current
    if previous is not None:
        if set(remaining) < previous:
            stalled, adjusted = 0, False
        else:
            stalled += 1
    action: Literal["continue", "adjust", "stop"] = (
        ("stop" if adjusted else "adjust") if stalled >= 2 and remaining else "continue"
    )
    return remaining, action
