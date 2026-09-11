"""Validate successful receipts against the exact frozen publication or repository request."""

from pydantic import JsonValue

from zeekagent.domain.git_operations import GitJobPayload
from zeekagent.domain.jobs import GitJobResult, ShareJobResult
from zeekagent.domain.shares import SharePreview


def share_receipt(value: JsonValue, preview: SharePreview) -> ShareJobResult:
    result = ShareJobResult.model_validate(value)
    if result.visibility != preview.visibility:
        raise ValueError("The reconciled visibility differs from the frozen preview.")
    return result


def git_receipt(value: JsonValue, operation_id: str, payload: GitJobPayload) -> GitJobResult:
    result = GitJobResult.model_validate(value)
    expected_head = (
        payload.commit
        if payload.request.action == "commit"
        else payload.target.head
        if payload.request.action == "push"
        else payload.target.remote_head
    )
    if (
        result.operation_id != operation_id
        or result.branch != payload.request.branch
        or expected_head is None
        or result.head != expected_head
    ):
        raise ValueError("The reconciled Git result differs from the frozen operation.")
    return result
