"""Durable operation identities and explicit evidence-backed reconciliation contracts."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, StrictBool, model_validator

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import ExecutionMode, NonemptyString, Page, Resource

Digest = Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")]
OperationStatus = Literal["not_started", "running", "succeeded", "failed", "unknown"]
UNKNOWN_OPERATION_REASON = "An operation has an unknown external result."
REVIEWED_OPERATIONS_REASON = "The previously unknown operation results have been reviewed."


class ExecutionContext(StrictModel):
    mode: ExecutionMode
    environment_id: str | None = None
    working_copy_id: str | None = None
    trusted_host_mcp: StrictBool = False


class Operation(Resource):
    permission_epoch: int = Field(default=0, ge=0, strict=True, exclude_if=lambda value: value == 0)
    run_id: str | None
    job_id: str | None
    invocation_id: str | None = None
    generation: PositiveInt | None = None
    action_digest: Digest
    normalized_action: dict[str, JsonValue]
    target: dict[str, JsonValue]
    execution_context: ExecutionContext
    status: OperationStatus = "not_started"
    result: JsonValue = None
    edited_from_approval_id: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def owner_is_unambiguous(self) -> Self:
        if (self.run_id is None) == (self.job_id is None):
            raise ValueError("An operation must have exactly one run or job owner.")
        if self.run_id is not None and self.generation is None:
            raise ValueError("A run operation must specify its generation.")
        return self


class OperationResolution(StrictModel):
    expected_version: PositiveInt
    action_digest: Digest
    database_epoch: NonemptyString | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    outcome: Literal["confirmed_succeeded", "confirmed_not_executed", "abort"]
    evidence_artifact_ids: Annotated[list[NonemptyString], Field(min_length=1)]
    result: JsonValue = None
    note: NonemptyString


OperationPage = Page[Operation]


class UnknownOperationReference(StrictModel):
    id: NonemptyString
    created_at: datetime
    version: PositiveInt
    generation: PositiveInt
    action_digest: Digest
    tool: str | None = None


class UnknownOperationPage(StrictModel):
    database_epoch: NonemptyString
    items: list[UnknownOperationReference]
    has_running_operations: bool = Field(default=False, exclude_if=lambda value: not value)
    next_cursor: str | None = None
