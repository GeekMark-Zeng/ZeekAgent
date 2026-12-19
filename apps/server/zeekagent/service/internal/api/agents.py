"""Versioned agent source management and frozen effective catalogs."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.runtime.agent.api.agents import AgentService
from zeekagent.domain.agents import Agent, AgentCreate, AgentPage, AgentPatch
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Agents"])


def service(request: Request) -> AgentService:
    value: AgentService = request.app.state.agents
    return value


Agents = Annotated[AgentService, Depends(service)]


@router.get("/agents", operation_id="listAgents")
async def list_agents(service: Agents, page: Paging, workspace_id: str | None = None) -> AgentPage:
    return await service.list(
        workspace_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.post(
    "/agents",
    operation_id="createAgent",
    status_code=201,
    response_model=Agent,
    openapi_extra=IDEMPOTENT,
)
async def create_agent(body: AgentCreate, service: Agents, key: IdempotencyKey) -> JSONResponse:
    return mutation_response(await service.create(body, key))


@router.get("/agents/{agent_id}", operation_id="getAgent")
async def get_agent(agent_id: str, service: Agents, response: Response) -> Agent:
    resource = await service.get(agent_id)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.patch(
    "/agents/{agent_id}", operation_id="patchAgent", response_model=Agent, openapi_extra=VERSIONED
)
async def patch_agent(
    agent_id: str, body: AgentPatch, service: Agents, version: ResourceVersion
) -> JSONResponse:
    return mutation_response(await service.change(agent_id, body, version))


@router.delete(
    "/agents/{agent_id}", operation_id="deleteAgent", status_code=204, openapi_extra=VERSIONED
)
async def delete_agent(agent_id: str, service: Agents, version: ResourceVersion) -> Response:
    await service.change(agent_id, None, version)
    return Response(status_code=204)
