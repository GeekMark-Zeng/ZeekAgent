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


class SourceAssignment[Revision](StrictModel):
    input_revision: Revision
    quote: NonemptyString
    occurrence: PositiveInt | None = None
    owner_index: Annotated[int, Field(strict=True, ge=0)] | None
    participant_indices: list[Annotated[int, Field(strict=True, ge=0)]]


class HyperSourceAssignment(SourceAssignment[PositiveInt]):
    """Bind an exact passage of a user input to responsibility in this plan."""


class ProposedWork(StrictModel):
    summary: NonemptyString
    proposals: list[HyperProposal] = Field(min_length=1)


class HyperPlan(ProposedWork):
    dependencies: list[HyperPlanDependency] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    source_assignments: list[HyperSourceAssignment] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class HyperPlanningOutput(HyperPlan):
    """New model decisions must declare a complete set of zero-based prerequisite edges."""

    dependencies: list[HyperPlanDependency] = Field(...)


class HyperPlanningRange(StrictModel):
    """Half-open character range in an authorized input projection."""

    start: int = Field(ge=0)
    end: int = Field(ge=0)


class HyperPlanningWindowSource(StrictModel):
    """Character offsets in the authorized projection, excluding file designation metadata."""

    input_id: NonemptyString
    input_revision: PositiveInt
    projection_digest: NonemptyString
    read_ranges: list[HyperPlanningRange] = Field(default_factory=list)
    selected_ranges: list[HyperPlanningRange] = Field(default_factory=list)


class HyperPlanningWindow(StrictModel):
    database_epoch: NonemptyString
    context_epoch: int = Field(ge=0)
    sources: list[HyperPlanningWindowSource]
    latest_sent_in_full: bool = False


class HyperModelFallback(StrictModel):
    """The accepted selection and the route that actually completed a coordination decision."""

    from_model_ref: NonemptyString
    model_ref: NonemptyString
    provider_id: NonemptyString
    provider_name: str | None = None
    endpoint_ref: NonemptyString
    reason: NonemptyString


class HyperPlanningReceipt(StrictModel):
    input_revision: PositiveInt
    status: Literal["queued", "planning", "proposed", "blocked", "held", "cancelled", "superseded"]
    job_id: str | None
    model_ref: str | None
    provider_name: str | None = None
    fallback: HyperModelFallback | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    responded_at: datetime | None = Field(default=None, exclude_if=lambda value: value is None)
    reason: str | None = None
    plan: HyperPlan | None = None
    summary: NonemptyString | None = Field(default=None, exclude_if=lambda value: value is None)
