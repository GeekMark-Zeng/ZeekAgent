"""Public work-item and prerequisite views; queue readiness is separate from execution."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.hyper_objectives import HyperExecutionPreferences
from zeekagent.domain.models import PositiveInt, StrictModel

HyperTaskState = Literal[
    "registered",
    "ready",
    "dispatched",
    "dispatch_blocked",
    "waiting_dependency",
    "awaiting_plan",
    "paused",
    "stopped",
    "review_required",
    "workspace_unavailable",
]


class HyperTaskSummary(StrictModel):
    id: str
    objective_id: str
    workspace_id: str
    workspace_name: str
    outcome: str
    input_revision: PositiveInt
    state: HyperTaskState
    ready_since: datetime | None
    dependency_count: int = Field(ge=0)
    version: PositiveInt


class HyperTaskDetail(HyperTaskSummary):
    source_input_id: str
    requirement_id: str
    requested_settings: HyperExecutionPreferences
    session_id: str | None
    development_id: str | None
    run_id: str | None = None
    dispatch_reason: str | None = None
    closure: str


class HyperTaskPage(StrictModel):
    items: list[HyperTaskSummary]
    next_cursor: str | None = None


class HyperPrerequisite(StrictModel):
    id: str
    upstream_outcome: str
    upstream_task_id: str | None
    required_result: str
    state: Literal["awaiting_workspace", "awaiting_delivery"]


class HyperPrerequisitePage(StrictModel):
    items: list[HyperPrerequisite]
    next_cursor: str | None = None
