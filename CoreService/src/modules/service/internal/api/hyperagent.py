"""Native coordination API; a workspace filter narrows discovery, not user identity."""

from typing import Annotated

from fastapi import APIRouter, Query, Request

from zeekagent.domain.hyperagent import HyperAgentPage, HyperWorkspacePage
from zeekagent.modules.hyperagent.api.directory import HyperAgent

router = APIRouter(prefix="/api/v1/hyperagent", tags=["HyperAgent"])
PageSize = Annotated[int, Query(ge=1, le=200)]
Cursor = Annotated[str | None, Query(min_length=1, max_length=256)]


@router.get(
    "/workspaces", operation_id="listHyperWorkspaces", summary="Browse coordination workspaces"
)
async def list_workspaces(
    request: Request,
    query: Annotated[str, Query(max_length=512)] = "",
    limit: PageSize = 50,
    cursor: Cursor = None,
) -> HyperWorkspacePage:
    """Read active registered workspace identities. Search only the directory, not project files."""
    coordinator: HyperAgent = request.app.state.hyperagent
    return await coordinator.workspaces(query=query, limit=limit, cursor=cursor)


@router.get("/agents", operation_id="listHyperAgents", summary="Browse workspace agents")
async def list_agents(
    request: Request,
    workspace_id: Annotated[str | None, Query(min_length=1, max_length=256)] = None,
    limit: PageSize = 50,
    cursor: Cursor = None,
) -> HyperAgentPage:
    """Read active workspace sessions and their current Run status without adopting them."""
    coordinator: HyperAgent = request.app.state.hyperagent
    return await coordinator.agents(workspace_id=workspace_id, limit=limit, cursor=cursor)
