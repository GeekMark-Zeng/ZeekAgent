"""Workspace, session, and history HTTP routes."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.agent.api.session_activity import SessionActivityService
from zeekagent.domain.jobs import Job, JobAccepted
from zeekagent.domain.resources import (
    Message,
    MessageHitPage,
    MessagePage,
    MessageRole,
    Session,
    SessionPage,
    SessionPatch,
    Turn,
    TurnPage,
    Workspace,
    WorkspaceCreate,
    WorkspacePage,
    WorkspacePatch,
)
from zeekagent.domain.session_activity import SessionActivity, SessionStop
from zeekagent.domain.session_starts import SessionFromMessage, SessionStarted
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED,
    VERSIONED_IDEMPOTENT,
    History,
    IdempotencyKey,
    Paging,
    Resources,
    ResourceVersion,
    mutation_response,
)
from zeekagent.service.internal.api.runs import Dispatch

router = APIRouter(prefix="/api/v1")


@router.get("/workspaces", operation_id="listWorkspaces", tags=["Workspaces"])
async def list_workspaces(
    service: Resources, page: Paging, archived: bool | None = None, deleted: bool = False
) -> WorkspacePage:
    result = await service.list_workspaces(
        page.limit, page.cursor, page.snapshot_cursor, archived, deleted
    )
    return WorkspacePage.model_validate(result.model_dump())


@router.post(
    "/workspaces",
    operation_id="createWorkspace",
    response_model=Workspace,
    status_code=201,
    tags=["Workspaces"],
    openapi_extra=IDEMPOTENT,
)
async def create_workspace(
    body: WorkspaceCreate, service: Resources, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(await service.create_workspace(body, key))


@router.get("/workspaces/{workspace_id}", operation_id="getWorkspace", tags=["Workspaces"])
async def get_workspace(workspace_id: str, service: Resources, response: Response) -> Workspace:
    resource = await service.get_workspace(workspace_id)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.patch(
    "/workspaces/{workspace_id}",
    operation_id="patchWorkspace",
    tags=["Workspaces"],
    openapi_extra=VERSIONED,
)
async def patch_workspace(
    workspace_id: str,
    body: WorkspacePatch,
    service: Resources,
    version: ResourceVersion,
    response: Response,
) -> Workspace:
    resource = await service.update_workspace(workspace_id, body, version)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.get("/sessions", operation_id="listSessions", tags=["Sessions"])
async def list_sessions(
    service: Resources,
    page: Paging,
    workspace_id: str | None = None,
    archived: bool | None = None,
    parent_session_id: str | None = None,
    deleted: bool = False,
) -> SessionPage:
    result = await service.list_sessions(
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
        workspace_id=workspace_id,
        archived=archived,
        parent_session_id=parent_session_id,
        deleted=deleted,
    )
    return SessionPage.model_validate(result.model_dump())


@router.post(
    "/sessions",
    operation_id="createSessionFromMessage",
    summary="Create a session from its first message",
    description=(
        "Atomically persist the session, first message, queued run and title job. "
        "Return immediately with a provisional first-message title and title_job_id. "
        "The first run takes priority; a durable job later updates session.title. "
        "Read final title usage from the job result. Title failure does not affect the run. "
        "Empty creation and client-supplied titles are rejected. "
        "Do not send the first message again."
    ),
    response_model=SessionStarted,
    status_code=201,
    tags=["Sessions"],
    openapi_extra=IDEMPOTENT,
)
async def create_session_from_message(
    body: SessionFromMessage, request: Request, queue: Dispatch, key: IdempotencyKey
) -> JSONResponse:
    result = await request.app.state.session_starts.create(body, key)
    queue.notify()
    return mutation_response(result)


@router.get("/sessions/{session_id}", operation_id="getSession", tags=["Sessions"])
async def get_session(session_id: str, service: Resources, response: Response) -> Session:
    resource = await service.get_session(session_id)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.get(
    "/sessions/{session_id}/title-job", operation_id="getSessionTitleJob", tags=["Sessions"]
)
async def get_session_title_job(session_id: str, request: Request, response: Response) -> Job:
    resource: Job = await request.app.state.session_starts.title_job(session_id)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.patch(
    "/sessions/{session_id}",
    operation_id="patchSession",
    tags=["Sessions"],
    openapi_extra=VERSIONED,
)
async def patch_session(
    session_id: str,
    body: SessionPatch,
    service: Resources,
    version: ResourceVersion,
    response: Response,
) -> Session:
    resource = await service.update_session(session_id, body, version)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.get("/sessions/{session_id}/messages", operation_id="listMessages", tags=["Messages"])
async def list_messages(
    session_id: str,
    service: History,
    page: Paging,
    role: MessageRole | None = None,
    invocation_id: str | None = None,
) -> MessagePage:
    result = await service.list_messages(
        session_id,
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
        role=role,
        invocation_id=invocation_id,
    )
    return MessagePage.model_validate(result.model_dump())


@router.get("/messages/search", operation_id="searchMessages", tags=["Messages"])
async def search_messages(
    query: Annotated[str, Query(min_length=1)],
    service: History,
    page: Paging,
    workspace_id: str | None = None,
    session_id: str | None = None,
    role: MessageRole | None = None,
    agent_name: str | None = None,
) -> MessageHitPage:
    result = await service.search(
        query,
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
        workspace_id=workspace_id,
        session_id=session_id,
        role=role,
        agent_name=agent_name,
    )
    return MessageHitPage.model_validate(result.model_dump())


@router.get("/messages/{message_id}", operation_id="getMessage", tags=["Messages"])
async def get_message(message_id: str, service: History, response: Response) -> Message:
    resource = await service.get_message(message_id)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.get("/sessions/{session_id}/turns", operation_id="listTurns", tags=["Messages"])
async def list_turns(
    session_id: str, service: History, page: Paging, latest_only: bool = False
) -> TurnPage:
    result = await service.list_turns(
        session_id, page.limit, page.cursor, page.snapshot_cursor, latest_only=latest_only
    )
    return TurnPage.model_validate(result.model_dump())


@router.get("/turns/{turn_id}", operation_id="getTurn", tags=["Messages"])
async def get_turn(turn_id: str, service: History, response: Response) -> Turn:
    resource = await service.get_turn(turn_id)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.delete(
    "/workspaces/{workspace_id}",
    operation_id="deleteWorkspace",
    status_code=204,
    tags=["Workspaces"],
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def delete_workspace(
    workspace_id: str, request: Request, version: ResourceVersion, key: IdempotencyKey
) -> Response:
    result = await request.app.state.lifecycle.delete_workspace(workspace_id, version, key)
    return Response(status_code=result.status_code, headers=result.headers)


@router.delete(
    "/sessions/{session_id}",
    operation_id="deleteSession",
    status_code=202,
    response_model=JobAccepted,
    tags=["Sessions"],
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def delete_session(
    session_id: str, request: Request, version: ResourceVersion, key: IdempotencyKey
) -> JSONResponse:
    result = await request.app.state.lifecycle.delete_session(session_id, version, key)
    dispatcher = getattr(request.app.state, "job_dispatcher", None)
    if dispatcher is not None:
        dispatcher.notify()
    return mutation_response(result)


@router.get(
    "/sessions/{session_id}/activity",
    operation_id="getSessionActivity",
    tags=["Sessions"],
    response_model=SessionActivity,
)
async def get_session_activity(session_id: str, request: Request) -> SessionActivity:
    service: SessionActivityService = request.app.state.session_activity
    return await service.get(session_id)


@router.post(
    "/sessions/{session_id}/stop",
    operation_id="stopSession",
    tags=["Sessions"],
    response_model=SessionActivity,
    status_code=202,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def stop_session(
    session_id: str,
    body: SessionStop,
    request: Request,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    result = await request.app.state.session_activity.stop(session_id, body, version, key)
    return mutation_response(result)
