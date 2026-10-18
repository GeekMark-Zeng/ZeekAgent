"""User-admitted development goals and frozen execution ownership."""

from typing import Literal

from pydantic import Field

from zeekagent.domain.models import StrictModel
from zeekagent.domain.module_pipeline_state import ModulePipelineState

DevelopmentAction = Literal["auto", "new", "continue"]
DevelopmentStatus = Literal[
    "open", "active", "waiting", "paused", "completed", "cancelled", "recovery_required"
]


class DevelopmentRouting(StrictModel):
    relation: Literal["new", "continue", "ambiguous"]
    development_id: str | None = None
    confidence: float = Field(default=0, ge=0, le=1)
    reason: str = Field(default="", max_length=4096)


class Development(StrictModel):
    id: str
    session_id: str
    goal: str = Field(max_length=32768)
    acceptance_criteria: list[str] = Field(default_factory=list)
    status: DevelopmentStatus = "open"
    mode: str
    revision: int = 1
    execution_epoch: int = 0
    active_run_id: str | None = None
    created_at: str
    updated_at: str
    completed_at: str | None = None
    baseline_refresh_required: bool = False
    module_pipeline: ModulePipelineState | None = None
    automatic_repair_limit: int | None = Field(default=None, ge=0, le=3)
    automatic_repair_receipts: list[str] = Field(default_factory=list, max_length=3)


class DevelopmentAdmission(StrictModel):
    development_id: str
    execution_epoch: int
    relation: Literal["new", "continue"]
    reason: str
