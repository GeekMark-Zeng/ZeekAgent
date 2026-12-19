"""Session-owned MCP connection admission, closure, and explicit catalog confirmation."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.execution.api.mcp_connections import McpConnectionService
from zeekagent.domain.mcp import (
    McpConnection,
    McpConnectionCreate,
    McpConnectionPage,
    McpTool,
    McpToolPage,
    McpToolPatch,
)
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["MCP"])


def service(request: Request) -> McpConnectionService:
    value: McpConnectionService = request.app.state.mcp_connections
    return value


Connections = Annotated[McpConnectionService, Depends(service)]


@router.get("/mcp-servers/{server_id}/connections", operation_id="listMcpConnections")
async def list_connections(
    server_id: str, service: Connections, page: Paging, session_id: str | None = None
) -> McpConnectionPage:
    return await service.list(
        server_id,
        session_id,
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
    )


@router.post(
    "/mcp-servers/{server_id}/connections",
    operation_id="createMcpConnection",
    description="Create a managed session connection. Writable isolated mounts must satisfy "
    "both current permissions and every frozen permission ceiling of an active run, at "
    "admission and again before container startup. Later permission expansion cannot widen "
    "the active run; an excluded writable mount returns permission_denied.",
    status_code=201,
    response_model=McpConnection,
    openapi_extra=IDEMPOTENT,
)
async def create_connection(
    server_id: str, body: McpConnectionCreate, service: Connections, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(await service.create(server_id, body, key))


@router.delete(
    "/mcp-servers/{server_id}/connections",
    operation_id="closeMcpConnection",
    status_code=204,
    openapi_extra=VERSIONED,
)
async def close_connection(
    server_id: str, session_id: str, service: Connections, version: ResourceVersion
) -> Response:
    await service.close(server_id, session_id, version)
    return Response(status_code=204)


@router.get("/mcp-servers/{server_id}/tools", operation_id="listMcpTools")
async def list_tools(
    server_id: str,
    service: Connections,
    page: Paging,
    session_id: Annotated[str | None, Query(min_length=1)] = None,
) -> McpToolPage:
    return await service.tools(
        server_id,
        session_id=session_id,
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
    )


@router.patch("/mcp-tools/{tool_id}", operation_id="patchMcpTool", openapi_extra=VERSIONED)
async def patch_tool(
    tool_id: str,
    body: McpToolPatch,
    service: Connections,
    version: ResourceVersion,
    response: Response,
) -> McpTool:
    tool = await service.patch_tool(tool_id, body, version)
    response.headers["ETag"] = f'"{tool.version}"'
    return tool
