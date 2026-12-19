"""Read and decide reviews, inspect and revoke reusable grants."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.execution.api.approvals import ApprovalService
from zeekagent.adapters.engines.langgraph.execution.api.grants import GrantService
from zeekagent.domain.approvals import (
    Approval,
    ApprovalDecision,
    ApprovalDecisionResult,
    ApprovalPage,
    ApprovalStatus,
    Grant,
    GrantPage,
    GrantScope,
)
from zeekagent.service.internal.api.dependencies import (
    VERSIONED,
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Approvals"])


def approval_service(request: Request) -> ApprovalService:
    service: ApprovalService = request.app.state.approvals
    return service


def grant_service(request: Request) -> GrantService:
    service: GrantService = request.app.state.grants
    return service


Approvals = Annotated[ApprovalService, Depends(approval_service)]
Grants = Annotated[GrantService, Depends(grant_service)]


@router.get("/approvals", operation_id="listApprovals")
async def list_approvals(
    service: Approvals,
    page: Paging,
    run_id: str | None = None,
    job_id: str | None = None,
    status: ApprovalStatus | None = None,
) -> ApprovalPage:
    return await service.list(
        run_id=run_id,
        job_id=job_id,
        status=status,
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
    )


@router.get("/approvals/{approval_id}", operation_id="getApproval")
async def get_approval(approval_id: str, service: Approvals, response: Response) -> Approval:
    approval = await service.get(approval_id)
    response.headers["ETag"] = f'"{approval.version}"'
    return approval


@router.post(
    "/approvals/{approval_id}/decisions",
    operation_id="decideApproval",
    response_model=ApprovalDecisionResult,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def decide_approval(
    approval_id: str,
    body: ApprovalDecision,
    service: Approvals,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(await service.decide(approval_id, body, version, key))


@router.get("/grants", operation_id="listGrants")
async def list_grants(
    service: Grants, page: Paging, scope: GrantScope | None = None, scope_id: str | None = None
) -> GrantPage:
    return await service.list(
        scope=scope,
        scope_id=scope_id,
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
    )


@router.get("/grants/{grant_id}", operation_id="getGrant")
async def get_grant(grant_id: str, service: Grants, response: Response) -> Grant:
    grant = await service.get(grant_id)
    response.headers["ETag"] = f'"{grant.version}"'
    return grant


@router.delete(
    "/grants/{grant_id}", operation_id="revokeGrant", status_code=204, openapi_extra=VERSIONED
)
async def revoke_grant(grant_id: str, service: Grants, version: ResourceVersion) -> Response:
    await service.revoke(grant_id, version)
    return Response(status_code=204)
