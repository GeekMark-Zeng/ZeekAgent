"""Run the requested specialists before development and resolve each outstanding handoff."""

from collections.abc import Mapping, Sequence
from typing import Literal

DEVELOPMENT = (
    ("requested_task", "specialist_results"),
    ("specialist_results", "agent"),
    ("agent", "task_boundary"),
)


def dispatch(requested: Sequence[str]) -> tuple[str, ...]:
    return tuple(requested)


def after_development(
    state: Mapping[str, object],
) -> Literal["executed", "coordination_guidance", "agent"]:
    if state.get("task_boundary_passed"):
        return "executed"
    return "coordination_guidance" if state.get("coordination_stalled") else "agent"
