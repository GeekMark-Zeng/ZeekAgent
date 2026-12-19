"""Declarative MCP server resources; mutations never launch or connect a server."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.runtime.execution.api.mcp_servers import McpServerService
from zeekagent.domain.mcp import McpServer, McpServerCreate, McpServerPage, McpServerPatch
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["MCP"])


def service(request: Request) -> McpServerService:
    value: McpServerService = request.app.state.mcp_servers
    return value


Servers = Annotated[McpServerService, Depends(service)]


@router.get("/mcp-servers", operation_id="listMcpServers")
async def list_servers(
    service: Servers, page: Paging, workspace_id: str | None = None
) -> McpServerPage:
    return await service.list(
        workspace_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.post(
    "/mcp-servers",
    operation_id="createMcpServer",
    status_code=201,
    response_model=McpServer,
    openapi_extra=IDEMPOTENT,
)
async def create_server(
    body: McpServerCreate, service: Servers, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(await service.create(body, key))


@router.get("/mcp-servers/{server_id}", operation_id="getMcpServer")
async def get_server(server_id: str, service: Servers, response: Response) -> McpServer:
    value = await service.get(server_id)
    response.headers["ETag"] = f'"{value.version}"'
    return value


@router.patch(
    "/mcp-servers/{server_id}",
    operation_id="patchMcpServer",
    response_model=McpServer,
    openapi_extra=VERSIONED,
)
async def patch_server(
    server_id: str, body: McpServerPatch, service: Servers, version: ResourceVersion
) -> JSONResponse:
    return mutation_response(await service.change(server_id, body, version))


@router.delete(
    "/mcp-servers/{server_id}",
    operation_id="deleteMcpServer",
    status_code=204,
    openapi_extra=VERSIONED,
)
async def delete_server(server_id: str, service: Servers, version: ResourceVersion) -> Response:
    await service.change(server_id, None, version)
    return Response(status_code=204)
