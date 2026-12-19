"""Action review and exact reusable authorization records."""

from datetime import datetime
from typing import Literal, Self

from pydantic import Field, JsonValue, StrictBool, model_validator

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.operations import Digest, ExecutionContext
from zeekagent.domain.resources import Page, Resource

ApprovalStatus = Literal["pending", "approved", "rejected", "superseded", "expired"]
GrantScope = Literal["session", "workspace", "user"]
Decision = Literal["approve", "reject", "edit"]


class Approval(Resource):
    operation_id: str
    run_id: str | None
    job_id: str | None
    generation: PositiveInt | None = None
    interrupt_ref: str | None = None
    request_version: PositiveInt
    action_digest: Digest
    normalized_action: dict[str, JsonValue]
    target: dict[str, JsonValue]
    high_risk: StrictBool
    allowed_decisions: list[Decision] = ["approve", "reject"]
    allowed_grant_scopes: list[Literal["none", "session", "workspace", "user"]]
    status: ApprovalStatus = "pending"
    continuation_job_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    editable_tool_name: str | None = Field(default=None, exclude_if=lambda value: value is None)
    editable_args: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    argument_schema: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    edited_from_approval_id: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def validate_owner_and_risk(self) -> Self:
        if (self.run_id is None) == (self.job_id is None):
            raise ValueError("An approval requires exactly one run or job owner.")
        if (self.run_id is not None) != (self.generation is not None):
            raise ValueError("Only run approvals require a generation.")
        if self.high_risk and self.allowed_grant_scopes != ["none"]:
            raise ValueError("High-risk approvals cannot create reusable grants.")
        if self.expires_at is not None and self.expires_at.tzinfo is None:
            raise ValueError("Approval expiration requires a timezone.")
        return self


class ApprovalDecision(StrictModel):
    expected_version: PositiveInt
    decision: Decision
    action_digest: Digest
    edited_args: dict[str, JsonValue] | None = None
    grant_scope: Literal["none", "session", "workspace", "user"] = "none"

    @model_validator(mode="after")
    def validate_edit_and_scope(self) -> Self:
        if self.decision == "edit" and self.edited_args is None:
            raise ValueError("Editing requires edited_args.")
        if self.decision != "approve" and self.grant_scope != "none":
            raise ValueError("Only approval can create a grant.")
        if self.decision != "edit" and self.edited_args is not None:
            raise ValueError("Only edit decisions accept edited_args.")
        return self


class ApprovalDecisionResult(StrictModel):
    approval: Approval
    grant_id: str | None = None
    new_approval_id: str | None = None
    resume_queued: bool = False


class Grant(Resource):
    scope: GrantScope
    scope_id: str
    fingerprint: Digest
    target: dict[str, JsonValue]
    execution_context: ExecutionContext
    source_grant_id: str | None = None
    revoked_at: datetime | None = None
    expires_at: datetime | None = None


ApprovalPage = Page[Approval]
GrantPage = Page[Grant]
