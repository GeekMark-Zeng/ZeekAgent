"""Reject unusable successful reconciliation before consuming an unknown operation."""

from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.jobs import job_row
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.git_operations import GitJobPayload
from zeekagent.domain.operation_receipts import git_receipt, share_receipt
from zeekagent.domain.operations import Operation, OperationResolution
from zeekagent.domain.shares import SharePreview
from zeekagent.integrations.mcp_receipts import decode_receipt, receipt_artifact_id
from zeekagent.persistence.artifact_tables import artifacts
from zeekagent.persistence.transactions import Transaction


async def prepare_resolution_artifacts(
    service: ArtifactService, operation: Operation, request: OperationResolution
) -> dict[str, Artifact]:
    if request.outcome != "confirmed_succeeded" or operation.normalized_action.get("kind") not in (
        "mcp_tool",
        "mcp_round",
    ):
        return {}
    try:
        identifier = receipt_artifact_id(operation, request.result)
        artifact, data = await service.content(identifier)
        if (
            artifact.origin.get("kind") == "tool"
            and artifact.origin.get("operation_id") != operation.id
        ) or artifact.origin.get("run_id", operation.run_id) != operation.run_id:
            raise ValueError("The saved artifact belongs to another operation.")
        decode_receipt(operation, request.result, data)
        return {identifier: artifact}
    except (ValueError, TypeError, RecursionError):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "The MCP receipt must contain a valid result for the matching operation.",
            422,
            details={"field": "result", "result_schema": "MCP result artifact"},
        ) from None


async def validate_resolution_receipt(
    transaction: Transaction,
    operation: Operation,
    request: OperationResolution,
    prepared: dict[str, Artifact],
) -> None:
    for identifier, expected in prepared.items():
        value = await transaction.connection.scalar(
            select(artifacts.c.snapshot_json).where(artifacts.c.id == identifier)
        )
        if value is None or Artifact.model_validate(value) != expected:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The verified receipt artifact changed before reconciliation.",
                409,
            )
    if request.outcome != "confirmed_succeeded" or operation.job_id is None:
        return
    owner = await job_row(transaction, operation.job_id)
    kind, action = owner["kind"], operation.normalized_action.get("tool")
    schema = None
    try:
        if kind == "share" and action == "create_gist":
            schema = "ShareJobResult"
            preview = SharePreview.model_validate(owner["payload_json"]["preview"])
            share_receipt(request.result, preview)
        elif kind == "git" and action in {"git_commit", "git_push", "git_pull"}:
            schema = "GitJobResult"
            payload = GitJobPayload.model_validate(owner["payload_json"])
            git_receipt(request.result, operation.id, payload)
    except ValueError:
        # Do not include submitted receipt values or persisted configuration in public errors.
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "The successful receipt must match the frozen operation before reconciliation.",
            422,
            details={"field": "result", "result_schema": schema},
        ) from None
