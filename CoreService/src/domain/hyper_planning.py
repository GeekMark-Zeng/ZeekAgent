"""Model proposals and host-owned receipts for a global coordination decision."""

from typing import Literal

from pydantic import Field

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString


class HyperProposal(StrictModel):
    outcome: NonemptyString
    workspace_reference: NonemptyString | None


class HyperPlan(StrictModel):
    summary: NonemptyString
    proposals: list[HyperProposal] = Field(min_length=1)


class HyperPlanningReceipt(StrictModel):
    input_revision: PositiveInt
    status: Literal["queued", "planning", "proposed", "blocked", "held", "cancelled", "superseded"]
    job_id: str | None
    model_ref: str | None
    provider_name: str | None = None
    reason: str | None = None
    plan: HyperPlan | None = None
