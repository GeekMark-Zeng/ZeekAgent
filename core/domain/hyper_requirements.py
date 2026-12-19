"""Verbatim source passages and the workspace responsibilities attached to them."""

from typing import Any, Literal, Self

from pydantic import Field

from zeekagent.domain.hyper_joint import HyperJointAttempt
from zeekagent.domain.models import PositiveInt, StrictModel


class HyperRequirementParticipant(StrictModel):
    outcome: str
    task_id: str | None
    workspace_id: str | None
    workspace_name: str | None


class HyperRequirementEvidence(StrictModel):
    joint: HyperJointAttempt | None = Field(default=None, exclude_if=lambda value: value is None)
    # Resolved from the current owned session on read, outside the stored proof digest.
    session_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    task_id: str
    run_id: str
    generation: PositiveInt
    snapshot_id: str
    snapshot_digest: str
    message_id: str
    message_version: PositiveInt
    message_digest: str
    check: str
    summary_digest: str | None = Field(default=None, exclude_if=lambda v: v is None)
    process_ids: list[str]

    @classmethod
    def primary_receipt(cls, stored: dict[str, Any]) -> Self:
        if "independent" in stored:
            stored = {key: value for key, value in stored.items() if key != "independent"}
        return cls.model_validate(stored)


class HyperWorkspaceEvidence(HyperRequirementEvidence):
    workspace_id: str
    workspace_name: str
    session_id: str


class HyperRequirement(StrictModel):
    last_joint_attempt: HyperJointAttempt | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    id: str
    source_input_id: str
    input_revision: PositiveInt
    start: int = Field(ge=0)
    end: PositiveInt
    text: str
    required: bool = Field(default=True, exclude_if=lambda value: value)
    owner_task_id: str | None
    participants: list[HyperRequirementParticipant]
    separate_acceptance: bool = Field(default=False, exclude_if=lambda value: not value)
    peer_evidence: list[HyperWorkspaceEvidence] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )
    state: Literal[
        "unassigned",
        "awaiting_workspace",
        "awaiting_evidence",
        "joint_evidence_required",
        "local_verified",
        "joint_verified",
        "evidence_stale",
        "review_required",
        "replaced",
    ]
    replacement_input_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    replacement_input_revision: PositiveInt | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    evidence: HyperRequirementEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class HyperRequirementPage(StrictModel):
    items: list[HyperRequirement]
    next_cursor: str | None
