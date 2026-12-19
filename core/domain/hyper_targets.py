"""A local workspace decision for one outcome of an accepted coordination plan."""

from typing import Literal

from pydantic import Field, field_validator

from zeekagent.domain.hyper_objectives import HyperEpochRequest
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString

TargetBasis = Literal[
    "id", "path", "alias", "user_choice", "native_task", "native_run", "existing_session", "binding"
]


class HyperTargetResolution(StrictModel):
    id: str
    version: PositiveInt
    objective_id: str
    source_input_id: str
    source_input_revision: PositiveInt | None = Field(default=None, exclude_if=lambda v: v is None)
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
    existing_task_required: bool = Field(default=False, exclude_if=lambda value: not value)
    original_execution_ref: str | None = Field(default=None, exclude_if=lambda value: value is None)
    instruction_received: bool = Field(default=False, exclude_if=lambda value: not value)
    adoption_run_id: str | None = Field(default=None, exclude_if=lambda value: value is None)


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


class HyperAdoptionCandidate(StrictModel):
    workspace_id: str
    workspace_name: str
    session_id: str
    session_title: str
    development_id: str
    goal: str
    run_id: str
    run_status: Literal[
        "queued", "running", "waiting_input", "waiting_approval", "paused", "succeeded"
    ] = "succeeded"
    source_version: str


class HyperAdoptionPage(StrictModel):
    items: list[HyperAdoptionCandidate]
    next_cursor: str | None = None


class HyperTaskAdoption(HyperEpochRequest):
    resolution_id: NonemptyString
    run_id: NonemptyString
    source_version: NonemptyString
