"""Local credential configuration endpoints exposing metadata only."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.runtime.execution.api.credentials import CredentialService
from zeekagent.domain.credentials import Credential, CredentialCreate
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED,
    IdempotencyKey,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Credentials"])


def credential_service(request: Request) -> CredentialService:
    service: CredentialService = request.app.state.credentials
    return service


Credentials = Annotated[CredentialService, Depends(credential_service)]


@router.post(
    "/credentials",
    operation_id="createCredential",
    response_model=Credential,
    status_code=201,
    openapi_extra=IDEMPOTENT,
)
async def create_credential(
    body: CredentialCreate, service: Credentials, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(await service.create(body, key))


@router.get("/credentials/{credential_id}", operation_id="getCredential")
async def get_credential(
    credential_id: str, service: Credentials, response: Response
) -> Credential:
    resource = await service.get(credential_id)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.delete(
    "/credentials/{credential_id}",
    operation_id="deleteCredential",
    status_code=204,
    openapi_extra=VERSIONED,
)
async def delete_credential(
    credential_id: str, service: Credentials, version: ResourceVersion
) -> Response:
    await service.revoke(credential_id, version)
    return Response(status_code=204)
