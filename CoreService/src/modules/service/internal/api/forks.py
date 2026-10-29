"""Frozen fork previews, isolated fork jobs, and complete session trees."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from zeekagent.domain.forks import ForkCreate, ForkPreview, ForkPreviewCreate, SessionTree
from zeekagent.domain.jobs import JobAccepted
from zeekagent.modules.service.internal.api.dependencies import (
    IDEMPOTENT,
    IdempotencyKey,
    mutation_response,
)
from zeekagent.modules.service.internal.application.session_trees import read_tree

router = APIRouter(prefix="/api/v1/sessions", tags=["Sessions"])


@router.get("/{session_id}/tree", operation_id="getSessionTree")
async def tree(session_id: str, request: Request) -> SessionTree:
    return await read_tree(
        request.app.state.connections.business,
        session_id,
        request.app.state.settings.forks.max_tree_sessions,
    )


@router.post(
    "/{session_id}/fork-previews",
    operation_id="previewFork",
    response_model=ForkPreview,
    status_code=201,
    openapi_extra=IDEMPOTENT,
)
async def preview(
    session_id: str, body: ForkPreviewCreate, key: IdempotencyKey, request: Request
) -> JSONResponse:
    return mutation_response(await request.app.state.fork_previews.create(session_id, body, key))


@router.post(
    "/{session_id}/forks",
    operation_id="createFork",
    response_model=JobAccepted,
    status_code=202,
    openapi_extra=IDEMPOTENT,
)
async def create(
    session_id: str, body: ForkCreate, key: IdempotencyKey, request: Request
) -> JSONResponse:
    return mutation_response(await request.app.state.forks.create(session_id, body, key))
