"""Public records for the local user's durable coordination conversation."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, field_validator

from zeekagent.domain.hyper_planning import HyperPlanningReceipt
from zeekagent.domain.models import PositiveInt, ReasoningEffort, StrictModel
from zeekagent.domain.resources import NonemptyString
from zeekagent.modules.contracts.api.permissions import PermissionLevel

HyperIntent = Literal["active", "paused", "stopped"]


class HyperState(StrictModel):
    coordinator_id: Literal["hyperagent"] = "hyperagent"
    database_epoch: str
    dispatch_enabled: bool
    config_revision: PositiveInt
    coordinator_model_ref: str | None
    effective_model_ref: str | None
    model_source: Literal["explicit", "user_default"]
    model_status: Literal["ready", "unconfigured", "unavailable"]
    model_reason: str | None = None
    effective_from: Literal["next_accepted_coordination_job"] = "next_accepted_coordination_job"


class HyperExecutionPreferences(StrictModel):
    """Receiver preferences, independently of authorization and the coordinator model."""

    model_ref: Annotated[str, Field(min_length=1)] | None = None
    reasoning_effort: ReasoningEffort | None = None
    permission_level: PermissionLevel | None = None


class HyperEpochRequest(StrictModel):
    database_epoch: str = Field(min_length=1, max_length=256)


class HyperModelPatch(HyperEpochRequest):
    coordinator_model_ref: NonemptyString | None


class HyperInputSubmit(HyperEpochRequest):
    text: str = Field(min_length=1)
    execution_settings: HyperExecutionPreferences | None = None

    @field_validator("text")
    @classmethod
    def require_message(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Enter a coordination message.")
        return value


class HyperInputReceipt(StrictModel):
    objective_id: str
    input_id: str
    input_revision: PositiveInt
    version: PositiveInt


class HyperObjectiveSummary(StrictModel):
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


class HyperObjectiveDetail(HyperObjectiveSummary):
    unassigned_required: int = Field(ge=0)
    work_item_count: int = Field(ge=0)
    planning: HyperPlanningReceipt | None = None


class HyperInputSummary(StrictModel):
    id: str
    issuer_kind: Literal["user", "coordinator"]
    text: str
    input_revision: PositiveInt
    delivery_state: str
    execution_settings: HyperExecutionPreferences | None
    created_at: datetime
    planning: HyperPlanningReceipt | None = None


class HyperInputPage(StrictModel):
    items: list[HyperInputSummary]
    next_cursor: str | None = None
