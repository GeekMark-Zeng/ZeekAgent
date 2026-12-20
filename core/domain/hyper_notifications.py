"""Read-only coordination notifications and an acknowledgement of the displayed revision."""

from datetime import datetime
from typing import Literal, Self

from pydantic import ConfigDict, Field, StrictBool, model_validator
from pydantic.json_schema import SkipJsonSchema

from zeekagent.domain.events import EventPosition
from zeekagent.domain.hyper_objectives import HyperEpochRequest
from zeekagent.domain.models import PositiveInt, StrictModel

NoticePurpose = Literal[
    "approval",
    "question",
    "workspace_choice",
    "blocked",
    "stage",
    "final",
    "workspace_report",
    "execution_summary",
    "milestone",
]
NoticeState = Literal["pending", "resolved", "recorded", "unavailable", "review_required"]


class HyperNotificationSource(StrictModel):
    kind: Literal[
        "approval", "question", "message", "run", "target", "working_copy", "workspace_report"
    ]
    id: str
    version: PositiveInt
    task_id: str | None = None
    workspace_id: str | None = None
    workspace_name: str | None = None
    session_id: str | None = None
    run_id: str | None = None
    generation: PositiveInt | None = None
    label: str | None = None
    digest: str | None = None
    report_kind: Literal["result", "needs_decision"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    milestone: Literal["checking", "rechecking", "repairing"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    count: PositiveInt | None = Field(default=None, exclude_if=lambda value: value is None)


VerificationIssue = Literal["failed", "blocked", "stale"]


class HyperExecutionResult(StrictModel):
    task_id: str
    workspace_id: str
    workspace_name: str
    session_id: str | None
    status: Literal["completed", "failed", "incomplete"]
    verification_status: Literal["completed", "incomplete", "not_applicable"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    verification_issue: VerificationIssue | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class HyperNotification(StrictModel):
    id: str
    objective_id: str
    objective_title: str
    purpose: NoticePurpose
    subject_id: str
    state: NoticeState
    semantic_revision: PositiveInt
    read_revision: int = Field(ge=0)
    published_at: datetime
    source_count: int = Field(ge=0)
    source: HyperNotificationSource | None = None
    stage_previews: list[HyperNotificationSource] = Field(
        default_factory=list, max_length=3, exclude_if=lambda value: not value
    )
    execution_summary: list[HyperExecutionResult] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )


class HyperNotificationPage(StrictModel):
    items: list[HyperNotification]
    unread_count: int = Field(ge=0)
    event_position: EventPosition | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reminder_count: int | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    next_cursor: str | None = None


class HyperNotificationPreferences(HyperEpochRequest):
    version: PositiveInt
    progress_in_conversation: bool = False
    stage_badge: bool = True


class HyperNotificationPreferencesPatch(HyperEpochRequest):
    model_config = ConfigDict(json_schema_extra={"minProperties": 2})
    progress_in_conversation: StrictBool | SkipJsonSchema[None] = None
    stage_badge: StrictBool | SkipJsonSchema[None] = None

    @model_validator(mode="after")
    def require_preferences(self) -> Self:
        changes = self.model_fields_set - {"database_epoch"}
        if not changes or any(getattr(self, field) is None for field in changes):
            raise ValueError("Specify a boolean value for each changed notification preference.")
        return self


class HyperNotificationMember(StrictModel):
    id: str
    state: NoticeState
    source: HyperNotificationSource | None = None


class HyperNotificationSources(StrictModel):
    items: list[HyperNotificationMember]
    next_cursor: str | None = None


class HyperNotificationRead(HyperEpochRequest):
    semantic_revision: PositiveInt


class HyperNotificationReadReceipt(StrictModel):
    notification_id: str
    objective_id: str
    read_revision: PositiveInt
