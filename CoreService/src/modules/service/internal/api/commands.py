"""Built-in command execution and stable completion snapshots."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from zeekagent.domain.commands import (
    CatalogKind,
    CatalogPage,
    CommandExecute,
    CommandPage,
    CommandResult,
)
from zeekagent.modules.service.internal.api.dependencies import (
    IDEMPOTENT,
    IdempotencyKey,
    Paging,
    mutation_response,
)
from zeekagent.modules.service.internal.application.commands import CommandService

router = APIRouter(prefix="/api/v1", tags=["Commands"])


@router.get("/commands", operation_id="listCommands")
async def commands(request: Request, page: Paging, session_id: str | None = None) -> CommandPage:
    service: CommandService = request.app.state.commands
    return await service.catalogs.command_page(
        session_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.get("/catalogs/{kind}", operation_id="getCatalog")
async def catalog(
    kind: CatalogKind,
    request: Request,
    page: Paging,
    session_id: str | None = None,
    query: str | None = None,
) -> CatalogPage:
    service: CommandService = request.app.state.commands
    return await service.catalogs.page(
        kind,
        session_id,
        query,
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
    )


@router.post(
    "/commands/execute",
    operation_id="executeCommand",
    response_model=CommandResult,
    openapi_extra=IDEMPOTENT,
)
async def execute(body: CommandExecute, request: Request, key: IdempotencyKey) -> JSONResponse:
    result = await request.app.state.commands.execute(body, key)
    dispatcher = getattr(request.app.state, "job_dispatcher", None)
    if dispatcher is not None:
        dispatcher.notify()
    return mutation_response(result)
