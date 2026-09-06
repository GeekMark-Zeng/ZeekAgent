"""Read the latest observed model context for a session or invocation."""

from fastapi import APIRouter, Request, Response

from zeekagent.application.contexts import ContextService
from zeekagent.domain.contexts import Context

router = APIRouter(prefix="/api/v1", tags=["Context"])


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
