"""Public work-item and prerequisite views; queue readiness is separate from execution."""

from datetime import datetime
from typing import Literal, Self

from pydantic import Field, model_validator

from zeekagent.domain.browser_screenshots import BrowserReportReference
from zeekagent.domain.developments import DevelopmentStatus
from zeekagent.domain.harness import HarnessMode
from zeekagent.domain.hyper_handoffs import HyperHandoffReference
from zeekagent.domain.hyper_objectives import (
    HyperEpochRequest,
    HyperExecutionPreferences,
    HyperIntent,
)
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString
from zeekagent.domain.runs import RunStatus
from zeekagent.domain.verification_policy import VerificationStrategy
from zeekagent.modules.contracts.api.permissions import PermissionLevel

TaskControl = Literal["pause", "resume", "stop", "detach"]
TaskManagement = Literal["managed", "detached", "source_retired"]
TaskPriority = Literal["normal", "urgent"]


class HyperTaskControlRequest(HyperEpochRequest):
    objective_id: NonemptyString | None = None
    session_id: NonemptyString | None = None
    run_id: NonemptyString | None = None

    @model_validator(mode="after")
    def complete_run_scope(self) -> Self:
        if (self.session_id is None) != (self.run_id is None):
            raise ValueError("A workspace control must identify both its session and its Run.")
        return self


class HyperTaskControlReceipt(StrictModel):
    objective_id: str
    task_id: str
    management_state: TaskManagement
    intent: HyperIntent
    control_epoch: PositiveInt
    version: PositiveInt


class HyperTaskPriorityPatch(HyperEpochRequest):
    objective_id: NonemptyString
    priority: TaskPriority


class HyperTaskPriorityReceipt(StrictModel):
    objective_id: str
    task_id: str
    priority: TaskPriority
    version: PositiveInt


HyperTaskState = Literal[
    "registered",
    "ready",
    "dispatched",
    "dispatch_blocked",
    "waiting_dependency",
    "waiting_session",
    "awaiting_revalidation",
    "awaiting_plan",
    "optional_deferred",
    "paused",
    "stopped",
    "detached",
    "review_required",
    "workspace_unavailable",
    "workspace_dispatch_paused",
]

HyperTaskActivity = Literal[
    HyperTaskState,
    "queued",
    "running",
    "waiting_input",
    "waiting_approval",
    "verifying_checkpoint",
    "checking_startup",
    "preparing_workspace",
    "waiting_capacity",
    "resume_waiting_capacity",
    "approved_waiting_capacity",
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
    harness_mode: HarnessMode | None = Field(default=None, exclude_if=lambda value: value is None)
    generation: PositiveInt
    run_status: RunStatus
    has_unknown_operations: bool = Field(default=False, exclude_if=lambda value: not value)
    verification_strategy: VerificationStrategy | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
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
    priority: TaskPriority = Field(default="normal", exclude_if=lambda value: value == "normal")
    ready_since: datetime | None
    created_at: datetime | None = Field(default=None, exclude_if=lambda value: value is None)
    dependency_count: int = Field(ge=0)
    version: PositiveInt


class HyperTaskDetail(HyperTaskSummary):
    browser_report: BrowserReportReference | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    dependency_revision: PositiveInt | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    settings_revision: PositiveInt
    objective_control_epoch: PositiveInt
    current_model_ref: str | None = None
    current_reasoning_effort: str | None = None
    permission_ceiling: PermissionLevel | None = None
    settings_source: Literal["original_instruction", "work_item"] = "original_instruction"
    model_change_status: Literal["pending", "held"] | None = None
    intent: HyperIntent
    objective_intent: HyperIntent
    management_state: TaskManagement
    control_epoch: PositiveInt
    run_permission: PermissionLevel | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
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


INSTRUCTION_REPLY_LENGTH = 220


class HyperInstructionReply(StrictModel):
    run_id: str
    generation: PositiveInt
    message_id: str
    message_version: PositiveInt
    message_digest: str
    replied_at: datetime
    excerpt: str = Field(max_length=INSTRUCTION_REPLY_LENGTH)
    summary: str | None = Field(
        default=None, max_length=INSTRUCTION_REPLY_LENGTH, exclude_if=lambda value: value is None
    )


class HyperInstructionReceipt(StrictModel):
    id: str
    source_input_id: str
    input_revision: PositiveInt
    message_id: str
    message_version: PositiveInt
    message_digest: str
    turn_id: str
    text: str
    status: Literal["delivered"] = "delivered"
    delivered_at: datetime
    source_excerpt: str | None = Field(
        default=None, max_length=INSTRUCTION_REPLY_LENGTH, exclude_if=lambda value: value is None
    )
    reply: HyperInstructionReply | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class HyperInstructionPage(StrictModel):
    items: list[HyperInstructionReceipt]
    next_cursor: str | None = None


class HyperInstructionSource(StrictModel):
    objective_id: str
    input_id: str
    input_revision: PositiveInt
    database_epoch: str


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
