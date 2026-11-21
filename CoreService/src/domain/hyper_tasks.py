"""Public work-item and prerequisite views; queue readiness is separate from execution."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.developments import DevelopmentStatus
from zeekagent.domain.hyper_handoffs import HyperHandoffReference
from zeekagent.domain.hyper_objectives import HyperExecutionPreferences
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.runs import RunStatus

HyperTaskState = Literal[
    "registered",
    "ready",
    "dispatched",
    "dispatch_blocked",
    "waiting_dependency",
    "awaiting_revalidation",
    "awaiting_plan",
    "paused",
    "stopped",
    "review_required",
    "workspace_unavailable",
]

HyperTaskActivity = Literal[
    HyperTaskState,
    "queued",
    "running",
    "waiting_input",
    "waiting_approval",
    "verifying_checkpoint",
    "resume_queued",
    "run_paused",
    "stopping",
    "execution_finished",
    "execution_failed",
    "session_unavailable",
]


class HyperPendingSubject(StrictModel):
    id: str
    version: PositiveInt
    label: str | None = None


class HyperCheckSummary(StrictModel):
    name: str
    status: Literal["passed", "failed", "blocked", "skipped", "missing", "stale"]
    required: bool


class HyperDeliveryReference(StrictModel):
    message_id: str
    message_version: PositiveInt
    message_digest: str
    verification_status: Literal["completed", "incomplete", "not_applicable"]
    file_count: int = Field(ge=0)
    user_ended: bool | None = None


class HyperTaskExecution(StrictModel):
    generation: PositiveInt
    run_status: RunStatus
    reason: str | None = None
    development_status: DevelopmentStatus | None = None
    checkpoint_id: str | None = None
    verification_snapshot_id: str | None = None
    checks: list[HyperCheckSummary] = Field(default_factory=list)
    delivery: HyperDeliveryReference | None = None
    delivery_gap: Literal["missing_receipt", "unverified_answer"] | None = None
    questions: list[HyperPendingSubject] = Field(default_factory=list)
    approvals: list[HyperPendingSubject] = Field(default_factory=list)


class HyperTaskSummary(StrictModel):
    id: str
    objective_id: str
    workspace_id: str
    workspace_name: str
    outcome: str
    input_revision: PositiveInt
    state: HyperTaskState
    activity: HyperTaskActivity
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
    execution: HyperTaskExecution | None = None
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
    state: Literal[
        "awaiting_workspace", "awaiting_delivery", "available", "read", "review_required"
    ]
    handoff: HyperHandoffReference | None = Field(default=None, exclude_if=lambda v: v is None)


class HyperPrerequisitePage(StrictModel):
    items: list[HyperPrerequisite]
    next_cursor: str | None = None
