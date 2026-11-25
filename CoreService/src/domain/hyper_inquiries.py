"""Read-only coordination exchanges, scoped workspace reports and their original references."""

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from zeekagent.domain.hyper_planning import HyperModelFallback
from zeekagent.domain.hyper_requirements import HyperRequirementParticipant
from zeekagent.domain.models import PositiveInt, StrictModel

InquiryKind = Literal["status", "review"]
READ_ONLY_STATES = ("status_report", "report_review")
NON_PLANNING_STATES = (
    *READ_ONLY_STATES,
    "workspace_profile",
    "workspace_registration",
    "coordination_preference",
    "work_item_settings",
    "delivery_reporting",
)
ReportText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
PurposeText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)
]


class HyperProgressHighlight(StrictModel):
    task_id: str
    workspace_name: str
    outcome: str
    activity: str


class HyperProgressSnapshot(StrictModel):
    captured_at: datetime
    plan_revision: PositiveInt
    intent: Literal["active", "paused", "stopped"]
    closure: Literal["open", "completed"]
    review_required: bool
    unassigned_required: int = Field(ge=0)
    activities: dict[str, Annotated[int, Field(ge=0)]]
    highlights: list[HyperProgressHighlight] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    delivery_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    delivery_revision: PositiveInt | None = Field(default=None, exclude_if=lambda v: v is None)
    verified_count: int | None = Field(default=None, ge=0, exclude_if=lambda v: v is None)


class HyperWorkspaceReportInput(StrictModel):
    """Only the report itself is supplied by the workspace model."""

    kind: Literal["progress", "result", "needs_decision"]
    summary: ReportText
    workspace_purpose: PurposeText | None = Field(default=None, exclude_if=lambda v: v is None)


class HyperReviewAdvice(StrictModel):
    summary: ReportText
    next_steps: list[ReportText]
    source_numbers: list[PositiveInt] = Field(min_length=1)


class ProposedAcceptanceOwner(StrictModel):
    requirement_id: ReportText
    owner_task_id: ReportText
    participant_task_ids: list[ReportText] = Field(min_length=1)
    source_number: PositiveInt


class ProposedDependencyChange(StrictModel):
    option_id: ReportText
    source_number: PositiveInt


class HyperDecisionReview(HyperReviewAdvice):
    assignments: list[ProposedAcceptanceOwner] = Field(default_factory=list)
    dependency_changes: list[ProposedDependencyChange] = Field(default_factory=list)


class HyperAcceptanceAssignment(StrictModel):
    requirement_id: str
    text: str
    owner_task_id: str
    owner_outcome: str
    owner_workspace_name: str
    participant_task_ids: list[str]
    source_report_id: str
    previous_owner: HyperRequirementParticipant | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class HyperReportReference(StrictModel):
    id: str
    kind: Literal["progress", "result", "needs_decision", "delivery"]
    version: PositiveInt
    digest: str
    workspace_id: str
    workspace_name: str
    task_id: str
    session_id: str
    run_id: str
    generation: PositiveInt


class HyperDependencyChange(StrictModel):
    edge_id: str
    rule_id: str
    required_result: str
    supplier: HyperRequirementParticipant
    recipient: HyperRequirementParticipant
    previous_supplier: HyperRequirementParticipant | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    previous_edge_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    source_report_id: str
    source_report: HyperReportReference | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class HyperWorkspaceReport(HyperReportReference):
    summary: str
    workspace_purpose: str | None = Field(default=None, exclude_if=lambda v: v is None)
    created_at: datetime
    review_id: str | None = None


class HyperWorkspaceReportPage(StrictModel):
    items: list[HyperWorkspaceReport]
    next_cursor: str | None = None


PROGRESS_EXCERPT_LENGTH = 180


class HyperProgressReportPreview(HyperReportReference):
    excerpt: str = Field(max_length=PROGRESS_EXCERPT_LENGTH)
    created_at: datetime


class HyperLatestProgressReport(StrictModel):
    objective_id: str
    report: HyperProgressReportPreview | None


class HyperInquiryReceipt(StrictModel):
    id: str
    fallback: HyperModelFallback | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    kind: InquiryKind
    snapshot: HyperProgressSnapshot
    status: Literal["recorded", "queued", "running", "answered", "blocked", "superseded"]
    model_ref: str | None = None
    responded_at: datetime | None = Field(default=None, exclude_if=lambda value: value is None)
    reason: str | None = None
    analysis: HyperReviewAdvice | None = None
    sources: list[HyperReportReference] = Field(default_factory=list)
    assignments: list[HyperAcceptanceAssignment] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    dependency_changes: list[HyperDependencyChange] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )


# Match the whole question so a mixed work request still reaches planning.
_PROGRESS_QUESTION = re.compile(
    r"(?:(?:what(?:'s| is) (?:the |our |its )?(?:current )?(?:status|progress)(?: so far)?)"
    r"|(?:how (?:is|are) (?:it|we|things|(?:the |this )(?:task|project|work|objective)) "
    r"(?:going|doing|progressing))|(?:any (?:progress|updates?)(?: so far)?)"
    r"|(?:status|progress) update"
    r"|(?:(?:\u8bf7\u95ee|\u770b\u4e00\u4e0b|\u67e5\u770b)?(?:\u76ee\u524d|\u73b0\u5728|\u5f53\u524d)?"
    r"(?:\u7684)?(?:\u4efb\u52a1|\u5de5\u4f5c|\u9879\u76ee|\u76ee\u6807)?(?:\u7684)?"
    r"(?:\u8fdb\u5ea6|\u8fdb\u5c55|\u72b6\u6001)(?:\u5982\u4f55|\u600e\u4e48\u6837|\u600e\u6837|"
    r"\u662f\u4ec0\u4e48|\u5230\u54ea\u4e86)?))",
    re.IGNORECASE,
)
_REPORT_QUESTION = re.compile(
    r"(?:what do the workspace reports say|(?:please )?(?:analy[sz]e|summari[sz]e|review) the "
    r"workspace reports"
    r"(?: and (?:recommend|suggest) next steps)?|(?:\u8bf7)?(?:\u6839\u636e)?\u5de5\u4f5c\u533a"
    r"(?:\u6c47\u62a5|\u62a5\u544a)"
    r"(?:\u5206\u6790\u98ce\u9669(?:\u5e76\u5efa\u8bae\u4e0b\u4e00\u6b65)?|"
    r"\u8bf4\u4e86\u4ec0\u4e48)|(?:\u8bf7)?(?:\u5206\u6790|\u603b\u7ed3)\u5de5\u4f5c\u533a"
    r"(?:\u6c47\u62a5|\u62a5\u544a))"
)


def inquiry_kind(text: str) -> InquiryKind | None:
    normalized = " ".join(text.strip().split()).rstrip("?!.\uff1f\uff01\u3002").strip().casefold()
    if normalized == "/status" or _PROGRESS_QUESTION.fullmatch(normalized):
        return "status"
    if (
        normalized == "/review"
        or normalized.startswith("/review ")
        or _REPORT_QUESTION.fullmatch(normalized)
    ):
        return "review"
    return None
