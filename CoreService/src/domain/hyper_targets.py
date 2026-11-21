"""A local workspace decision for one outcome of an accepted coordination plan."""

from typing import Literal

from pydantic import Field, field_validator

from zeekagent.domain.hyper_objectives import HyperEpochRequest
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString

TargetBasis = Literal["id", "path", "alias", "user_choice"]


class HyperTargetResolution(StrictModel):
    id: str
    version: PositiveInt
    objective_id: str
    source_input_id: str
    input_revision: PositiveInt
    proposal_index: int = Field(ge=0)
    outcome: str
    workspace_reference: str | None
    state: Literal["needs_reference", "needs_choice", "registered"]
    candidates: list[HyperWorkspaceSummary]
    workspace: HyperWorkspaceSummary | None
    basis: TargetBasis | None
    work_item_id: str | None
    answer_text: str | None
    instruction_received: bool = Field(default=False, exclude_if=lambda value: not value)


class HyperTargetPage(StrictModel):
    items: list[HyperTargetResolution]
    next_cursor: str | None = None


class HyperTargetLookup(HyperEpochRequest):
    resolution_id: NonemptyString
    reference: NonemptyString

    @field_validator("reference")
    @classmethod
    def require_reference(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Enter a workspace name, ID or full path.")
        return value


class HyperTargetAnswer(HyperEpochRequest):
    text: NonemptyString
