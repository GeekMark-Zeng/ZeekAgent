"""Workflow document conversion produces drafts, never executable versions."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from zeekagent.api.dependencies import IDEMPOTENT, IdempotencyKey, mutation_response
from zeekagent.application.workflow_conversion import WorkflowConversionService
from zeekagent.domain.workflows import WorkflowConversion, WorkflowConversionResult

router = APIRouter(prefix="/api/v1", tags=["Workflows"])


@router.post(
    "/workflow-conversions",
    operation_id="convertWorkflow",
    response_model=WorkflowConversionResult,
    openapi_extra=IDEMPOTENT,
)
async def convert_workflow(
    body: WorkflowConversion, request: Request, key: IdempotencyKey
) -> JSONResponse:
    service: WorkflowConversionService = request.app.state.workflow_conversion
    return mutation_response(await service.convert(body, key))
