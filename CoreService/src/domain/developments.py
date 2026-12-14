"""User-admitted development goals and frozen execution ownership."""

from typing import Literal

from pydantic import Field

from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.models import StrictModel
from zeekagent.domain.module_pipeline_state import ModulePipelineState
from zeekagent.domain.verification_policy import VerificationPolicy

DevelopmentAction = Literal["auto", "new", "continue"]
TASK_RELATION_CHOICE_THRESHOLD = 0.20
DevelopmentStatus = Literal[
    "open", "active", "waiting", "paused", "completed", "cancelled", "recovery_required"
]


class DevelopmentRouting(StrictModel):
    relation: Literal["new", "continue"]
    development_id: str | None = None
    confidence: float = Field(
        ge=0,
        le=1,
        description="Confidence in the best supported relationship. Below "
        f"{TASK_RELATION_CHOICE_THRESHOLD:.2f} means the "
        "request has almost no usable evidence to distinguish the alternatives.",
    )
    reason: str = Field(default="", max_length=4096)


class Development(StrictModel):
    harness: HarnessPolicy | None = Field(default=None, exclude_if=lambda v: v is None)
    id: str
    session_id: str
    goal: str = Field(max_length=32768)
    acceptance_criteria: list[str] = Field(default_factory=list)
    status: DevelopmentStatus = "open"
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
    verification_policy: VerificationPolicy | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class DevelopmentAdmission(StrictModel):
    development_id: str
    execution_epoch: int
    relation: Literal["new", "continue"]
    reason: str
