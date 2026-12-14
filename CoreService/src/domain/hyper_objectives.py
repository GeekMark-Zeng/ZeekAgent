"""Public records for the local user's durable coordination conversation."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from zeekagent.domain.harness import HarnessMode
from zeekagent.domain.hyper_handoffs import HyperFileHandoff, HyperFileHandoffState
from zeekagent.domain.hyper_inquiries import HyperInquiryReceipt, HyperReportReference
from zeekagent.domain.hyper_joint import HyperJointCheck, HyperSourceVersion
from zeekagent.domain.hyper_message_quote import HyperMessageQuote
from zeekagent.domain.hyper_planning import HyperPlanningReceipt
from zeekagent.domain.hyper_profile_commands import HyperProfileEdit
from zeekagent.domain.hyper_reporting import HyperDeliveryReporting
from zeekagent.domain.hyper_requirements import HyperWorkspaceEvidence
from zeekagent.domain.hyper_synthesis import HyperSynthesis
from zeekagent.domain.hyper_workspace_registration import HyperWorkspaceRegistrationState
from zeekagent.domain.models import PositiveInt, ReasoningEffort, StrictModel
from zeekagent.domain.resources import NonemptyString
from zeekagent.domain.verification_policy import VerificationStrategy
from zeekagent.modules.contracts.api.permissions import PermissionLevel

HyperIntent = Literal["active", "paused", "stopped"]


class StartupRecoveryProgress(StrictModel):
    phase: Literal["checking", "completed"]
    total: int = Field(ge=0)
    remaining: int = Field(ge=0)
    needs_review: int = Field(ge=0)


class HyperExecutionCapacity(StrictModel):
    service_limit: PositiveInt
    managed_limit: PositiveInt
    foreground_active: int = Field(ge=0)
    managed_executing: int = Field(ge=0)
    managed_reserved: int = Field(ge=0)
    available: int = Field(ge=0)


class HyperState(StrictModel):
    coordinator_id: Literal["hyperagent"] = "hyperagent"
    database_epoch: str
    enabled: bool = True
    dispatch_enabled: bool
    max_active_work_items: PositiveInt = 5
    capacity: HyperExecutionCapacity | None = Field(default=None, exclude_if=lambda v: v is None)
    config_revision: PositiveInt
    coordinator_model_ref: str | None
    effective_model_ref: str | None
    model_source: Literal["explicit", "user_default"]
    model_status: Literal["ready", "unconfigured", "unavailable"]
    model_reason: str | None = None
    effective_from: Literal["next_accepted_coordination_job"] = "next_accepted_coordination_job"
    startup_recovery: StartupRecoveryProgress | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


class HyperExecutionPreferences(StrictModel):
    """Receiver preferences, independently of authorization and the coordinator model."""

    harness_mode: HarnessMode | None = Field(default=None, exclude_if=lambda value: value is None)
    model_ref: Annotated[str, Field(min_length=1)] | None = None
    reasoning_effort: ReasoningEffort | None = None
    permission_level: PermissionLevel | None = None
    verification_strategy: VerificationStrategy | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


class HyperEpochRequest(StrictModel):
    database_epoch: str = Field(min_length=1, max_length=256)


class HyperModelPatch(HyperEpochRequest):
    model_config = ConfigDict(json_schema_extra={"minProperties": 2})
    coordinator_model_ref: NonemptyString | None = None
    enabled: Annotated[bool, Field(strict=True)] | SkipJsonSchema[None] = None
    dispatch_enabled: Annotated[bool, Field(strict=True)] | SkipJsonSchema[None] = None
    max_active_work_items: PositiveInt | SkipJsonSchema[None] = None

    @model_validator(mode="after")
    def require_change(self) -> Self:
        if not self.model_fields_set - {"database_epoch"}:
            raise ValueError("Specify a coordinator setting.")
        for name in ("enabled", "dispatch_enabled", "max_active_work_items"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} requires a value.")
        return self


class HyperInputSubmit(HyperEpochRequest):
    text: str = Field(min_length=1)
    interpretation: Literal["conversation"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    reply_to: HyperMessageQuote | None = Field(default=None, exclude_if=lambda value: value is None)
    continue_from: HyperReportReference | None = Field(default=None, exclude_if=lambda v: v is None)
    execution_settings: HyperExecutionPreferences | None = None
    new_task_settings: HyperExecutionPreferences | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    file_handoffs: list[HyperFileHandoff] = Field(default_factory=list, exclude_if=lambda v: not v)

    @field_validator("file_handoffs")
    @classmethod
    def unique_destinations(cls, rules: list[HyperFileHandoff]) -> list[HyperFileHandoff]:
        pairs: dict[tuple[str, str], set[str | None]] = {}
        for rule in rules:
            used = pairs.setdefault(
                (rule.producer_workspace_id, rule.recipient_workspace_id), set()
            )
            if (
                rule.required_result in used
                or None in used
                or (used and rule.required_result is None)
            ):
                raise ValueError("Give each file for a workspace pair a distinct delivery purpose.")
            used.add(rule.required_result)
        return rules

    @field_validator("text")
    @classmethod
    def require_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Enter a coordination message.")
        return value

    @model_validator(mode="after")
    def validate_conversation_fields(self) -> Self:
        if self.reply_to is not None and self.interpretation != "conversation":
            raise ValueError("Reply to quoted messages through the conversation.")
        if self.new_task_settings is not None and (
            self.interpretation != "conversation" or self.execution_settings is not None
        ):
            raise ValueError(
                "New task settings apply only to an independent task requested "
                "through conversation."
            )
        return self


class HyperInputReceipt(StrictModel):
    objective_id: str
    input_id: str
    input_revision: PositiveInt
    version: PositiveInt


class HyperObjectiveSummary(StrictModel):
    conversation_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    directory_status: (
        Literal[
            "queued",
            "running",
            "cancelling",
            "cancelled",
            "failed",
            "recovery_required",
            "created",
            "registered",
            "reused",
        ]
        | None
    ) = Field(default=None, exclude_if=lambda v: v is None)
    id: str
    title: str
    intent: HyperIntent
    closure: str
    review_required: bool
    input_revision: PositiveInt
    requirements_revision: PositiveInt
    context_epoch: PositiveInt
    control_epoch: PositiveInt
    version: PositiveInt
    created_at: datetime
    updated_at: datetime


class HyperObjectivePage(StrictModel):
    items: list[HyperObjectiveSummary]
    next_cursor: str | None = None


class HyperUnreadMessages(StrictModel):
    objective_id: str | None
    message_id: str
    revision: int = Field(ge=1)
    changed_at: datetime
    token: str


class HyperConversationRead(HyperEpochRequest):
    objective_id: NonemptyString | None = None
    token: str = Field(min_length=1, max_length=128)


class HyperConversation(StrictModel):
    id: str
    title: str
    latest_objective_id: str | None
    objective_count: int = Field(ge=0)
    created_at: datetime
    updated_at: datetime
    topic: str | None = Field(default=None, exclude_if=lambda value: value is None)
    unread: list[HyperUnreadMessages] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class HyperConversationPage(StrictModel):
    items: list[HyperConversation]
    next_cursor: str | None = None


class HyperFinalReport(StrictModel):
    task_id: str
    process_id: str
    artifact_id: str


class HyperFinalNotice(StrictModel):
    synthesis: HyperSynthesis | None = Field(default=None, exclude_if=lambda v: v is None)
    id: str
    input_revision: PositiveInt
    requirements_revision: PositiveInt
    outcome_count: PositiveInt
    unverified_optional_count: int = Field(default=0, ge=0, exclude_if=lambda value: not value)
    published_at: datetime
    joint_reports: list[HyperFinalReport] = Field(default_factory=list, exclude_if=lambda v: not v)
    reporting: HyperDeliveryReporting | None = Field(default=None, exclude_if=lambda v: v is None)


class HyperDeliveryOutcome(StrictModel):
    peer_evidence: list[HyperWorkspaceEvidence] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    synthesis: HyperSynthesis | None = Field(default=None, exclude_if=lambda v: v is None)
    joint_check: HyperJointCheck | None = Field(default=None, exclude_if=lambda v: v is None)
    id: str
    requirement: str
    required: bool = Field(default=True, exclude_if=lambda value: value)
    state: Literal[
        "local_verified",
        "joint_verified",
        "evidence_stale",
        "review_required",
        "optional_not_delivered",
        "coordinator_verified",
    ]
    reply: HyperReportReference | None = Field(default=None, exclude_if=lambda v: v is None)
    check: str | None = Field(default=None, exclude_if=lambda v: v is None)
    verification_summary: str | None = Field(default=None, exclude_if=lambda v: v is None)
    source_citations_verified: bool = Field(default=False, exclude_if=lambda v: not v)
    snapshot_digest: str | None = Field(default=None, exclude_if=lambda v: v is None)
    process_ids: list[str] = Field(default_factory=list, exclude_if=lambda v: not v)
    file_version: HyperSourceVersion | None = Field(default=None, exclude_if=lambda v: v is None)


class HyperDeliveryOutcomePage(StrictModel):
    items: list[HyperDeliveryOutcome]
    next_cursor: str | None


class HyperObjectiveDetail(HyperObjectiveSummary):
    synthesis: HyperSynthesis | None = Field(default=None, exclude_if=lambda v: v is None)
    restore_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    has_reviewed_tasks: bool = Field(default=False, exclude_if=lambda value: not value)
    completion: HyperFinalNotice | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    unassigned_required: int = Field(ge=0)
    work_item_count: int = Field(ge=0)
    planning: HyperPlanningReceipt | None = None


class HyperInputDelivery(StrictModel):
    work_item_id: str
    workspace_id: str
    workspace_name: str
    outcome: str
    session_id: str | None
    state: Literal["pending", "held", "delivered", "cancelled", "superseded"]
    reason: str | None = None
    continue_from: HyperReportReference | None = Field(default=None, exclude_if=lambda v: v is None)


class HyperTaskSettingsReceipt(StrictModel):
    task_id: str
    task_title: str | None = Field(default=None, exclude_if=lambda value: not value)
    objective_id: str
    settings_revision: PositiveInt
    requested_settings: HyperExecutionPreferences
    model_effect: Literal["next_turn", "pending_restart", "unchanged"]
    permission_effect: Literal["next_tool", "next_run", "unchanged"]
    run_id: str | None = None


class HyperInputSummary(StrictModel):
    id: str
    issuer_kind: Literal["user", "coordinator"]
    text: str
    reply_to: HyperMessageQuote | None = Field(default=None, exclude_if=lambda value: value is None)
    input_revision: PositiveInt
    delivery_state: str
    reporting: HyperDeliveryReporting | None = Field(default=None, exclude_if=lambda v: v is None)
    additional_targets_plan_revision: PositiveInt | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    profile_edit: HyperProfileEdit | None = Field(default=None, exclude_if=lambda v: v is None)
    workspace_registrations: list[HyperWorkspaceRegistrationState] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    deliveries: list[HyperInputDelivery] = Field(default_factory=list, exclude_if=lambda v: not v)
    setting_changes: list[HyperTaskSettingsReceipt] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    completions: list[HyperFinalNotice] = Field(default_factory=list, exclude_if=lambda v: not v)
    execution_settings: HyperExecutionPreferences | None
    file_handoffs: list[HyperFileHandoffState] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    created_at: datetime
    planning: HyperPlanningReceipt | None = None
    inquiry: HyperInquiryReceipt | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class HyperInputPage(StrictModel):
    items: list[HyperInputSummary]
    next_cursor: str | None = None
