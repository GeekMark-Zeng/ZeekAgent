"""Bind editable single-effect tool reviews to durable original tool-call ownership."""

from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry
from sqlalchemy import select

from zeekagent.adapters.storage.api.approval_tables import approvals
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.approvals import Approval, ApprovalDecision
from zeekagent.domain.encoded_files import ContentWriteFileInput
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.domain.serialization import canonical_json


@dataclass(frozen=True)
class EditableToolReview:
    run_id: str
    invocation_id: str
    tool_name: str
    arguments: dict[str, Any]
    schema: dict[str, Any]
    request_version: int = 1
    edited_from: str | None = None

    def matches(self, run_id: str | None, invocation_id: str | None) -> bool:
        return self.run_id == run_id and self.invocation_id == invocation_id


editable_review: ContextVar[EditableToolReview | None] = ContextVar(
    "editable_tool_review", default=None
)


def reviewed_schema(review: EditableToolReview, operation: Operation) -> dict[str, Any]:
    """Use the actual effect's input contract when a public tool has multiple backends."""
    if (
        review.tool_name == "write_file"
        and operation.normalized_action.get("kind") == "external_file"
    ):
        return ContentWriteFileInput.model_json_schema()
    return review.schema


def validate_edited_arguments(approval: Approval, arguments: dict[str, Any]) -> None:
    if approval.argument_schema is None or approval.editable_args is None:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "This action does not expose editable arguments.", 422
        )
    try:
        Draft202012Validator(approval.argument_schema, registry=Registry()).validate(arguments)
    except Exception as error:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Edited arguments do not satisfy the reviewed tool schema.",
            422,
        ) from error
    if canonical_json(arguments) == canonical_json(approval.editable_args):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "An edit must change the tool arguments.", 422
        )


async def saved_edit(
    database: Database, run_id: str, invocation_id: str, logical_key: str, *, mcp: bool
) -> tuple[Approval, dict[str, Any]] | None:
    async with database.engine.connect() as connection:
        rows = (
            await connection.execute(
                select(approvals.c.snapshot_json, approvals.c.decision_json)
                .join(operations, operations.c.id == approvals.c.operation_id)
                .where(
                    operations.c.run_id == run_id,
                    operations.c.snapshot_json["invocation_id"].as_string() == invocation_id,
                    operations.c.logical_key == logical_key + (":mcp" if mcp else ""),
                    operations.c.status == "not_started",
                    approvals.c.status == "superseded",
                )
                .order_by(approvals.c.request_version.desc())
            )
        ).all()
    for raw, decision in rows:
        if not isinstance(decision, dict) or decision.get("decision") != "edit":
            continue
        approval = Approval.model_validate(raw)
        request = ApprovalDecision.model_validate(decision)
        assert request.edited_args is not None
        if approval.run_id != run_id or request.action_digest != approval.action_digest:
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The saved edit scope changed.", 409)
        validate_edited_arguments(approval, request.edited_args)
        return approval, request.edited_args
    return None
