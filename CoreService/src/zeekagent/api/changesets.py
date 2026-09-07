"""Capture, read, review and apply exact immutable proposals."""

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)
from zeekagent.domain.changes import (
    ChangeFilePage,
    ChangeSet,
    ChangeSetAbandon,
    ChangeSetApply,
    ChangeSetCreate,
    ChangeSetDecision,
    ChangeSetPage,
)
from zeekagent.domain.jobs import JobAccepted

router = APIRouter(prefix="/api/v1", tags=["Changes"])


@router.post(
    "/changesets/{changeset_id}/abandon",
    operation_id="abandonChangeApply",
    response_model=JobAccepted,
    status_code=202,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def abandon_apply(
    changeset_id: str,
    body: ChangeSetAbandon,
    version: ResourceVersion,
    key: IdempotencyKey,
    request: Request,
) -> JSONResponse:
    return mutation_response(
        await request.app.state.change_apply.abandon(changeset_id, body, version, key)
    )


@router.post(
    "/working-copies/{copy_id}/changesets",
    operation_id="createChangeSet",
    response_model=JobAccepted,
    status_code=202,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def create_changeset(
    copy_id: str,
    body: ChangeSetCreate,
    version: ResourceVersion,
    key: IdempotencyKey,
    request: Request,
) -> JSONResponse:
    return mutation_response(await request.app.state.changesets.create(copy_id, body, version, key))


@router.get("/working-copies/{copy_id}/changesets", operation_id="listChangeSets")
async def list_changesets(copy_id: str, page: Paging, request: Request) -> ChangeSetPage:
    value: ChangeSetPage = await request.app.state.changesets.list(
        copy_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )
    return value


@router.get("/changesets/{changeset_id}", operation_id="getChangeSet")
async def get_changeset(changeset_id: str, request: Request, response: Response) -> ChangeSet:
    value: ChangeSet = await request.app.state.changesets.get(changeset_id)
    response.headers["ETag"] = f'"{value.version}"'
    return value


@router.get("/changesets/{changeset_id}/files", operation_id="listChangeFiles")
async def list_files(changeset_id: str, page: Paging, request: Request) -> ChangeFilePage:
    value: ChangeFilePage = await request.app.state.changesets.files(
        changeset_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )
    return value


@router.post(
    "/changesets/{changeset_id}/decisions",
    operation_id="decideChanges",
    response_model=ChangeSet,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def decide_changes(
    changeset_id: str,
    body: ChangeSetDecision,
    version: ResourceVersion,
    key: IdempotencyKey,
    request: Request,
) -> JSONResponse:
    return mutation_response(
        await request.app.state.changesets.decide(changeset_id, body, version, key)
    )


@router.post(
    "/changesets/{changeset_id}/apply",
    operation_id="applyChanges",
    response_model=JobAccepted,
    status_code=202,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def apply_changes(
    changeset_id: str,
    body: ChangeSetApply,
    version: ResourceVersion,
    key: IdempotencyKey,
    request: Request,
) -> JSONResponse:
    return mutation_response(
        await request.app.state.change_apply.accept(changeset_id, body, version, key)
    )
