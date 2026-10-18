"""Durable questions backed by native LangGraph interrupts."""

from typing import Annotated, Any

from langgraph.types import interrupt
from pydantic import Field

from zeekagent.application.approvals import ApprovalService
from zeekagent.application.run_inputs import RunInputService
from zeekagent.domain.approvals import GrantScope
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import StrictModel
from zeekagent.domain.operations import Operation


class AskUserInput(StrictModel):
    prompt: Annotated[str, Field(min_length=1, max_length=4000)]
    options: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list, max_length=20
    )


async def review_operation(
    service: ApprovalService,
    operation: Operation,
    high_risk: bool,
    grant_scopes: tuple[GrantScope, ...] = (),
) -> None:
    from zeekagent.application.mode_handoff_inputs import (
        handoff_review_id,
        resolved_handoff_review,
    )

    async with service.database.engine.connect() as connection:
        transferred = await handoff_review_id(connection, operation)
    if transferred is not None:
        current = await service.get(transferred)
        async with service.database.engine.connect() as connection:
            if await resolved_handoff_review(
                connection, operation, current, high_risk=high_risk, grant_scopes=grant_scopes
            ):
                return
    approval = await service.request(operation.id, high_risk=high_risk, grant_scopes=grant_scopes)
    value = interrupt({"kind": "approval", "approval_id": approval.id})
    current = await service.get(approval.id)
    if current.status != "approved" or value != {"approval_id": current.id, "status": "approved"}:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The user did not approve this operation.", 403
        )


async def prepare_question(
    inputs: RunInputService,
    run_id: str,
    generation: int,
    logical_key: str,
    arguments: dict[str, Any],
    *,
    decision_kind: str | None = None,
) -> str:
    request = AskUserInput.model_validate(arguments)
    return await inputs.request_question(
        run_id,
        generation,
        request.prompt,
        {
            **({"x-zeek-decision": decision_kind} if decision_kind else {}),
            "type": "object",
            "required": ["content_blocks"],
            "properties": {
                "attachments": {"type": "array", "maxItems": 0},
                "mentioned_agents": {"type": "array", "maxItems": 0},
                "selected_skill_ids": {"type": "array", "maxItems": 0},
                "content_blocks": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 1,
                    "items": {
                        "type": "object",
                        "required": ["type", "text"],
                        "properties": {
                            "type": {"const": "text"},
                            "text": {
                                "type": "string",
                                "minLength": 1,
                                "maxLength": 16384,
                                "examples": list(request.options),
                            },
                        },
                    },
                },
            },
        },
        "The agent requested user input.",
        request_key=logical_key,
    )


async def ask_user(
    inputs: RunInputService,
    run_id: str,
    generation: int,
    logical_key: str,
    arguments: dict[str, Any],
    *,
    decision_kind: str | None = None,
) -> dict[str, Any]:
    identifier = await prepare_question(
        inputs,
        run_id,
        generation,
        logical_key,
        arguments,
        decision_kind=decision_kind,
    )
    answer = interrupt({"kind": "question", "question_id": identifier})
    return {"question_id": identifier, "answer": answer}
