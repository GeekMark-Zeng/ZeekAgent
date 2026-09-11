"""Reject unusable successful reconciliation before consuming an unknown operation."""

from zeekagent.application.jobs import job_row
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.git_operations import GitJobPayload
from zeekagent.domain.operation_receipts import git_receipt, share_receipt
from zeekagent.domain.operations import Operation, OperationResolution
from zeekagent.domain.shares import SharePreview
from zeekagent.persistence.transactions import Transaction


async def validate_resolution_receipt(
    transaction: Transaction, operation: Operation, request: OperationResolution
) -> None:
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
