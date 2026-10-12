"""Read the latest observed model context for a session or invocation."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    ResourceVersion,
    mutation_response,
)
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_clear import ContextClearService
from zeekagent.application.context_pins import ContextPinService
from zeekagent.application.contexts import ContextService
from zeekagent.domain.context_pins import ContextPins, ContextPinsUpdate
from zeekagent.domain.contexts import Context, ContextClear, ContextClearResult, ContextHistoryPage
from zeekagent.domain.manual_compression import (
    CompressionApplyResult,
    CompressionPreviewResult,
    ContextCompression,
)

router = APIRouter(prefix="/api/v1", tags=["Context"])


@router.get("/sessions/{session_id}/contexts", operation_id="listSessionContexts")
async def list_session_contexts(
    session_id: str,
    request: Request,
    after_version: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> ContextHistoryPage:
    return await ContextService(request.app.state.connections.business).history(
        session_id, after_version=after_version, limit=limit
    )


@router.post(
    "/sessions/{session_id}/context/compressions",
    operation_id="compressContext",
    response_model=CompressionPreviewResult | CompressionApplyResult,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def compress_context(
    session_id: str,
    body: ContextCompression,
    request: Request,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(
        await request.app.state.manual_compression.execute(session_id, body, version, key)
    )


def pin_service(request: Request) -> ContextPinService:
    database = request.app.state.connections.business
    return ContextPinService(database, ArtifactService(database, request.app.state.settings))


@router.post(
    "/sessions/{session_id}/context/clear",
    operation_id="clearContext",
    response_model=ContextClearResult,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def clear_context(
    session_id: str,
    body: ContextClear,
    request: Request,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(
        await ContextClearService(request.app.state.connections.business).clear(
            session_id, body, version, key
        )
    )


@router.get("/sessions/{session_id}/context/pins", operation_id="getContextPins")
async def get_pins(session_id: str, request: Request, response: Response) -> ContextPins:
    result = await pin_service(request).prepare(session_id)
    response.headers["ETag"] = f'"{result.version}"'
    return result


@router.put(
    "/sessions/{session_id}/context/pins",
    operation_id="setContextPins",
    response_model=ContextPins,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def update_pins(
    session_id: str,
    body: ContextPinsUpdate,
    request: Request,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(await pin_service(request).replace(session_id, body, version, key))


@router.get("/sessions/{session_id}/context", operation_id="getSessionContext")
async def get_session_context(session_id: str, request: Request, response: Response) -> Context:
    result = await ContextService(request.app.state.connections.business).get(session_id=session_id)
    response.headers["ETag"] = f'"{result.version}"'
    return result


@router.get("/invocations/{invocation_id}/context", operation_id="getInvocationContext")
async def get_invocation_context(
    invocation_id: str, request: Request, response: Response
) -> Context:
    result = await ContextService(request.app.state.connections.business).get(
        invocation_id=invocation_id
    )
    response.headers["ETag"] = f'"{result.version}"'
    return result
