"""References to the material authorized for one native coordination model request."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.hyper_inquiries import HyperReportReference
from zeekagent.domain.hyper_planning import HyperPlanningRange
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.runs import Usage


class HyperMemoryRetrieval(StrictModel):
    provider_id: str
    model: str
    status: Literal["searched", "unavailable", "source_changed"]
    indexed_items: int = Field(default=0, ge=0)
    semantic_hits: int = Field(default=0, ge=0)
    elapsed_ms: int = Field(default=0, ge=0)
    usage: Usage = Field(default_factory=Usage)


class HyperContextSource(StrictModel):
    kind: Literal[
        "user_input",
        "workspace_report",
        "delivery",
        "file_handoff",
        "requirement",
        "work_item",
        "memory",
    ]
    resource_id: str
    version: PositiveInt
    digest: str
    policy_revision: PositiveInt
    included: bool
    available: bool = True
    has_planning_passages: bool = Field(default=False, exclude_if=lambda v: not v)
    projection_digest: str | None = Field(default=None, exclude_if=lambda v: v is None)
    label: str | None = Field(default=None, exclude_if=lambda v: v is None)
    input_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    input_revision: PositiveInt | None = Field(default=None, exclude_if=lambda v: v is None)
    input_digest: str | None = Field(default=None, exclude_if=lambda v: v is None)
    start_offset: int | None = Field(default=None, ge=0, exclude_if=lambda v: v is None)
    end_offset: PositiveInt | None = Field(default=None, exclude_if=lambda v: v is None)
    report: HyperReportReference | None = Field(default=None, exclude_if=lambda v: v is None)
    retrieval_method: Literal["keyword", "semantic"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


class HyperContextDecision(StrictModel):
    id: str
    decision_id: str
    job_id: str
    kind: Literal["planning", "report_review"]
    model_ref: str
    provider_id: str
    endpoint_ref: str
    input_revision: PositiveInt
    requirements_revision: PositiveInt
    control_epoch: PositiveInt
    context_epoch: PositiveInt
    source_count: int = Field(ge=0)
    prepared_at: datetime


class HyperObjectiveContext(StrictModel):
    objective_id: str
    database_epoch: str
    context_epoch: PositiveInt
    items: list[HyperContextDecision]
    next_cursor: str | None = None


class HyperContextSources(StrictModel):
    items: list[HyperContextSource]
    next_cursor: str | None = None


class HyperContextPassage(HyperPlanningRange):
    text: str


class HyperContextInputPassages(StrictModel):
    input_id: str
    input_revision: PositiveInt
    mode: Literal["full", "excerpts"]
    original_differs: bool = Field(default=False, exclude_if=lambda v: not v)
    items: list[HyperContextPassage]
    next_cursor: str | None = None


class HyperContextClearReceipt(StrictModel):
    objective_id: str
    context_epoch: PositiveInt
    restarted_decisions: int = Field(ge=0)
