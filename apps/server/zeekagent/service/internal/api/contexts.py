"""Read the latest observed model context for a session or invocation."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.context.api.context_window import (
    SessionContextWindowService,
)
from zeekagent.adapters.engines.runtime.context.api.context_clear import ContextClearService
from zeekagent.adapters.storage.api.contexts import ContextService
from zeekagent.domain.contexts import (
    Context,
    ContextClear,
    ContextClearResult,
    ContextHistoryPage,
    SessionContextWindow,
)
from zeekagent.domain.manual_compression import (
    CompressionApplyResult,
    CompressionPreviewResult,
    ContextCompression,
)
from zeekagent.service.internal.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Context"])


@router.get("/sessions/{session_id}/context/window", operation_id="getSessionContextWindow")
async def get_session_context_window(session_id: str, request: Request) -> SessionContextWindow:
    return await SessionContextWindowService(
        request.app.state.connections.business, request.app.state.settings
    ).get(session_id)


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
