"""External OAuth transactions and the exact single-use callback exception to GET reads."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.execution.api.authorizations import AuthorizationService
from zeekagent.domain.authorizations import Authorization, AuthorizationCreate, OAuthCallbackResult
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    IdempotencyKey,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["MCP"])


def service(request: Request) -> AuthorizationService:
    value: AuthorizationService = request.app.state.authorizations
    return value


Authorizations = Annotated[AuthorizationService, Depends(service)]


@router.post(
    "/mcp-servers/{server_id}/authorizations",
    operation_id="createMcpAuthorization",
    status_code=201,
    response_model=Authorization,
    openapi_extra=IDEMPOTENT,
)
async def create_authorization(
    server_id: str, body: AuthorizationCreate, service: Authorizations, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(await service.create(server_id, body, key))


@router.get("/authorizations/{authorization_id}", operation_id="getAuthorization")
async def get_authorization(
    authorization_id: str, service: Authorizations, response: Response
) -> Authorization:
    value = await service.get(authorization_id)
    response.headers["ETag"] = f'"{value.version}"'
    response.headers["Cache-Control"] = "no-store"
    return value


@router.get(
    "/authorizations/{authorization_id}/callback", operation_id="completeAuthorizationCallback"
)
async def callback(
    authorization_id: str,
    request: Request,
    response: Response,
    service: Authorizations,
    state: Annotated[str, Query(min_length=1, max_length=2048)],
    code: Annotated[str | None, Query(min_length=1, max_length=8192)] = None,
    error: Annotated[str | None, Query(min_length=1, max_length=1024)] = None,
    error_description: Annotated[str | None, Query(max_length=4096)] = None,
    iss: Annotated[str | None, Query(max_length=4096)] = None,
) -> OAuthCallbackResult:
    if any(
        len(request.query_params.getlist(name)) > 1
        for name in ("state", "code", "error", "error_description", "iss")
    ):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "OAuth callback parameters must be unique.", 422
        )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return await service.callback(authorization_id, state, code, error, iss)
