"""Local, source-bound evidence and explicit decisions for recovered coordination work."""

from datetime import datetime
from typing import Literal

from pydantic import Field, JsonValue, field_validator, model_validator

from zeekagent.domain.hyper_objectives import HyperEpochRequest, HyperIntent
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.operations import Digest
from zeekagent.domain.resources import NonemptyString
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.contracts.api.permissions import PermissionLevel

Comparison = Literal[
    "matched", "original_unavailable", "different_lineage", "objective_unavailable", "legacy_report"
]
ReviewReason = Literal[
    "new_instruction_allowed",
    "stopped",
    "history_unavailable",
    "execution_recorded",
    "unknown_effects",
    "workspace_changed",
    "scope_changed",
    "requires_reconciliation",
    "dependency_review_required",
    "partially_readmitted",
    "readmitted",
]
FileComparison = Literal["matches", "changed", "missing", "unavailable"]


def workspace_binding(root: str, identity: dict[str, int], location_epoch: int) -> str:
    persisted_identity: dict[str, JsonValue] = dict(identity)
    return content_digest([root, persisted_identity, location_epoch])


class HyperRestoreTaskFacts(StrictModel):
    workspace_id: str
    workspace_name: str
    workspace_root: str
    workspace_binding: Digest
    workspace_available: bool
    outcome: str
    intent: HyperIntent
    management_state: str
    dispatch_state: str
    closure: str
    input_revision: PositiveInt
    scope_digest: Digest
    session_id: str | None = None
    run_id: str | None = None
    run_status: str | None = None
    generation: PositiveInt | None = None
    run_count: int = Field(ge=0)
    succeeded_operations: int = Field(ge=0)
    unsettled_operations: int = Field(ge=0)
    unsettled_operation_id: str | None = None
    published_files: int = Field(ge=0)
    execution_recorded: bool


class HyperRestoreTaskReview(StrictModel):
    task_id: str
    backup: HyperRestoreTaskFacts | None
    last_known: HyperRestoreTaskFacts | None
    reason: ReviewReason
    file_count: int = Field(default=0, ge=0)
    permission_ceiling: PermissionLevel | None = Field(default=None, exclude_if=lambda v: v is None)
    continued_input_id: str | None = Field(default=None, exclude_if=lambda v: v is None)


class HyperRestoreFileVersion(StrictModel):
    receipt_id: str
    run_id: str
    generation: PositiveInt
    digest: Digest | None


class HyperRestoreFile(StrictModel):
    id: str
    path: str
    backup: HyperRestoreFileVersion | None
    last_known: HyperRestoreFileVersion | None
    current_state: FileComparison | None = Field(default=None, exclude_if=lambda v: v is None)


class HyperRestoreFilePage(StrictModel):
    items: list[HyperRestoreFile]
    next_cursor: str | None = None


class HyperRestoreReview(StrictModel):
    objective_id: str
    database_epoch: str
    restore_id: str
    restored_at: datetime
    review_digest: Digest | None
    comparison: Comparison
    eligibility: ReviewReason
    backup_intent: HyperIntent | None
    last_known_intent: HyperIntent | None
    backup_input_revision: PositiveInt | None
    last_known_input_revision: PositiveInt | None
    task_count: int = Field(ge=0)
    items: list[HyperRestoreTaskReview] = Field(default_factory=list)
    next_cursor: str | None = None


class HyperRestoreDecision(StrictModel):
    restore_id: NonemptyString
    review_digest: Digest
    remaining_instruction: NonemptyString
    task_id: NonemptyString | None = Field(default=None, exclude_if=lambda v: v is None)
    permission_level: PermissionLevel | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def require_scoped_permission(self) -> "HyperRestoreDecision":
        if self.permission_level is not None and not self.task_id:
            raise ValueError("Select the work item for this permission.")
        return self

    @field_validator("remaining_instruction")
    @classmethod
    def meaningful_instruction(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Describe the work that is still required.")
        return value


class HyperResumeRequest(HyperEpochRequest):
    restore_review: HyperRestoreDecision | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
