"""Workflow document conversion produces drafts, never executable versions."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.runtime.execution.api.workflow_conversion import (
    WorkflowConversionService,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import JobAccepted
from zeekagent.domain.workflows import WorkflowConversion, WorkflowConversionResult
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    IdempotencyKey,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Workflows"])


@router.post(
    "/workflow-conversions",
    operation_id="convertWorkflow",
    response_model=WorkflowConversionResult,
    responses={
        202: {
            "model": JobAccepted,
            "description": "Conversation draft accepted for background processing.",
        }
    },
    openapi_extra=IDEMPOTENT,
)
async def convert_workflow(
    body: WorkflowConversion, request: Request, key: IdempotencyKey
) -> JSONResponse:
    if body.source == "conversation":
        dispatcher = request.app.state.job_dispatcher
        if dispatcher is None or dispatcher.stopping:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The background executor is not started.", 503
            )
        result = await request.app.state.workflow_drafting.accept(body, key)
        dispatcher.notify()
        return mutation_response(result)
    service: WorkflowConversionService = request.app.state.workflow_conversion
    return mutation_response(await service.convert(body, key))
