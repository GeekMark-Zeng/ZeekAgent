"""Read-only coordination notifications and an acknowledgement of the displayed revision."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.hyper_objectives import HyperEpochRequest
from zeekagent.domain.models import PositiveInt, StrictModel

NoticePurpose = Literal[
    "approval", "question", "workspace_choice", "blocked", "stage", "final", "workspace_report"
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


class HyperNotificationPage(StrictModel):
    items: list[HyperNotification]
    unread_count: int = Field(ge=0)
    next_cursor: str | None = None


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
