"""Read user-visible task identities and explicitly abandon settled developments."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.runtime.execution.api.resources import ResourceService
from zeekagent.adapters.storage.api.development_repository import (
    abandon_development,
    get_development,
    list_developments,
)
from zeekagent.adapters.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.domain.developments import Development
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import StrictModel
from zeekagent.service.internal.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    ResourceVersion,
    database,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Runs"])
Store = Annotated[Database, Depends(database)]


class DevelopmentPage(StrictModel):
    items: list[Development]


class DevelopmentAbandon(StrictModel):
    pass


@router.get(
    "/sessions/{session_id}/developments",
    operation_id="listSessionDevelopments",
    response_model=DevelopmentPage,
)
async def development_list(session_id: str, store: Store) -> DevelopmentPage:
    await ResourceService(store).get_session(session_id)
    async with store.engine.connect() as connection:
        return DevelopmentPage(items=await list_developments(connection, session_id))


@router.post(
    "/developments/{development_id}/abandon",
    operation_id="abandonDevelopment",
    response_model=Development,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def development_abandon(
    development_id: str,
    request: DevelopmentAbandon,
    store: Store,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    async def mutate(transaction: Transaction) -> MutationResult:
        current = await get_development(transaction.connection, development_id)
        if current.revision != version:
            raise ServiceError(ErrorCode.VERSION_CONFLICT, "The development version changed.", 412)
        current = await abandon_development(transaction.connection, development_id)
        return MutationResult(
            status_code=200,
            body=current.model_dump(mode="json"),
            headers={"ETag": f'"{current.revision}"'},
        )

    return mutation_response(
        await store.mutate(
            "POST",
            "/developments/" + development_id + "/abandon",
            key,
            request.model_dump(mode="json"),
            mutate,
            semantic_headers={"If-Match": f'"{version}"'},
        )
    )
