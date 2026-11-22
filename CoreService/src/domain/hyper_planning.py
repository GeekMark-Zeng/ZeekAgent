"""Model proposals and host-owned receipts for a global coordination decision."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString

PlanView = Literal["full", "summary"]


class HyperProposal(StrictModel):
    outcome: NonemptyString
    workspace_reference: NonemptyString | None


class HyperPlanDependency(StrictModel):
    upstream_index: Annotated[int, Field(strict=True, ge=0)]
    downstream_index: Annotated[int, Field(strict=True, ge=0)]
    required_result: NonemptyString


class HyperSourceAssignment(StrictModel):
    """Bind an exact passage of a user input to responsibility in this plan."""

    input_revision: PositiveInt
    quote: NonemptyString
    occurrence: PositiveInt | None = None
    owner_index: Annotated[int, Field(strict=True, ge=0)] | None
    participant_indices: list[Annotated[int, Field(strict=True, ge=0)]]


class HyperPlan(StrictModel):
    summary: NonemptyString
    proposals: list[HyperProposal] = Field(min_length=1)
    dependencies: list[HyperPlanDependency] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    source_assignments: list[HyperSourceAssignment] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class HyperPlanningOutput(HyperPlan):
    """New model decisions must declare a complete set of zero-based prerequisite edges."""

    dependencies: list[HyperPlanDependency] = Field(...)


class HyperPlanningReceipt(StrictModel):
    input_revision: PositiveInt
    status: Literal["queued", "planning", "proposed", "blocked", "held", "cancelled", "superseded"]
    job_id: str | None
    model_ref: str | None
    provider_name: str | None = None
    responded_at: datetime | None = Field(default=None, exclude_if=lambda value: value is None)
    reason: str | None = None
    plan: HyperPlan | None = None
    summary: NonemptyString | None = Field(default=None, exclude_if=lambda value: value is None)
