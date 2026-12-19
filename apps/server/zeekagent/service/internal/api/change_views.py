"""Read-only Git and execution change projections for clients."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from zeekagent.adapters.engines.langgraph.agent.api.run_change_views import RunChangeViews
from zeekagent.domain.change_views import (
    ChangeView,
    FileChangePreview,
    GitChangeArea,
    RunChanges,
    WorkspaceGitChanges,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import Digest
from zeekagent.domain.file_tools import FilePath
from zeekagent.domain.workspace_preview import WorkspacePreview
from zeekagent.service.internal.api.dependencies import checkpoint_store
from zeekagent.service.internal.application.workspace_change_views import (
    WorkspaceChangeViews,
    read_preview,
)

router = APIRouter(prefix="/api/v1", tags=["Changes"])
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]
DocumentId = Annotated[str, Query(pattern="^[0-9a-f]{32}$")]


@router.get(
    "/workspaces/{workspace_id}/preview",
    operation_id="getWorkspacePreview",
    summary="Browse files within the current workspace",
    description="List one directory or preview a regular file as passive text or raster image. "
    "Paths are relative to the registered root. Links, traversal and Git metadata are denied. "
    "Set full=true for indexed text without truncation. Pass its document_id and offset "
    "for subsequent rows; a changed file or expired index returns 409.",
)
async def workspace_preview(
    workspace_id: str,
    request: Request,
    response: Response,
    path: Annotated[str, Query(min_length=1, max_length=4096)] = ".",
    limit: Limit = 200,
    offset: Offset = 0,
    full: bool = False,
    document_id: DocumentId | None = None,
) -> WorkspacePreview:
    if document_id and not full:
        raise ServiceError(ErrorCode.INVALID_REQUEST, "Use full=true with document_id.", 422)
    response.headers["Cache-Control"] = "no-store"
    return await read_preview(
        request.app.state.connections.business,
        request.app.state.change_documents,
        workspace_id,
        path,
        offset,
        limit,
        full,
        document_id,
    )


def check_page(view: ChangeView | None, token: str | None, offset: int) -> None:
    if (token and not view) or (offset and not token):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Use a view and its document_id to request further rows.",
            422,
        )


@router.get(
    "/workspaces/{workspace_id}/git-changes",
    operation_id="getWorkspaceGitChanges",
    summary="Read current workspace Git changes",
    description="Read staged, unstaged, untracked and conflicted paths without modifying the "
    "workspace or Git index. Nested workspaces are scoped to their registered directory. "
    "Pass the returned revision with subsequent offsets; changed listings return 409. "
    "A directory outside any repository returns not_repository. No model call is made.",
)
async def git_changes(
    workspace_id: str,
    request: Request,
    response: Response,
    limit: Limit = 200,
    offset: Offset = 0,
    revision: Digest | None = None,
) -> WorkspaceGitChanges:
    response.headers["Cache-Control"] = "no-store"
    return await WorkspaceChangeViews(request.app.state.connections.business).overview(
        workspace_id, limit, offset, revision
    )


@router.get(
    "/workspaces/{workspace_id}/git-diff",
    operation_id="getWorkspaceGitDiff",
    summary="Preview one current Git file change",
    description="Use a relative path and area returned by getWorkspaceGitChanges, for example "
    "path=src/app.ts and area=unstaged. Optional revision binds the index, HEAD and path listing; "
    "the first read captures working file bytes. Set view=diff, full, before or after for an "
    "indexed comparison. Pass its document_id and offset for subsequent rows of the same "
    "capture. The legacy inline preview remains bounded.",
)
async def git_diff(
    workspace_id: str,
    path: FilePath,
    area: GitChangeArea,
    request: Request,
    response: Response,
    revision: Digest | None = None,
    view: ChangeView | None = None,
    document_id: DocumentId | None = None,
    offset: Offset = 0,
) -> FileChangePreview:
    check_page(view, document_id, offset)
    response.headers["Cache-Control"] = "no-store"
    return await WorkspaceChangeViews(request.app.state.connections.business).diff(
        workspace_id,
        path,
        area,
        revision,
        documents=request.app.state.change_documents,
        view=view,
        document_id=document_id,
        offset=offset,
    )


@router.get(
    "/runs/{run_id}/changes",
    operation_id="getRunChanges",
    summary="List confirmed file changes from one task execution",
    description="Coalesce confirmed writes in the authoritative session workspace, including "
    "accepted child publications. Candidate and external writes are excluded. Unknown and active "
    "operations remain explicitly counted. Results use recorded snapshots, not current files; "
    "pass the returned revision when paging to avoid mixing updated results.",
)
async def run_changes(
    run_id: str,
    request: Request,
    response: Response,
    limit: Limit = 200,
    offset: Offset = 0,
    revision: Digest | None = None,
) -> RunChanges:
    response.headers["Cache-Control"] = "no-store"
    return await RunChangeViews(request.app.state.artifacts).overview(
        run_id, limit, offset, revision
    )


@router.get(
    "/sessions/{session_id}/file-changes",
    operation_id="getSessionFileChanges",
    summary="Read the latest task with confirmed file changes",
    description="Select the newest run in this session with confirmed net workspace file changes. "
    "Read-only, reverted and private-candidate-only runs do not replace the previous result. "
    "Returns null when no run changed files. Use the returned run_id for recorded diffs, and "
    "revision for pagination. A newer matching run invalidates an old pagination revision.",
)
async def session_file_changes(
    session_id: str,
    request: Request,
    response: Response,
    limit: Limit = 200,
    offset: Offset = 0,
    revision: Digest | None = None,
) -> RunChanges | None:
    response.headers["Cache-Control"] = "no-store"
    return await RunChangeViews(request.app.state.artifacts).latest(
        session_id, limit, offset, revision
    )


@router.get(
    "/runs/{run_id}/change-diff",
    operation_id="getRunChangeDiff",
    summary="Preview a task file from recorded before and after snapshots",
    description="Use a path from getRunChanges, for example path=src/app.ts. Later manual edits "
    "and Git commits do not change this preview. Set view=diff, full, before or after, then pass "
    "its document_id and offset to read further rows. Binary, missing and discontinuous "
    "snapshots are explicit omissions. "
    "Use delivery_message_id instead of revision to open a file from a specific "
    "confirmed delivery, or checkpoint_id for the verification snapshots retained "
    "at a saved checkpoint.",
)
async def run_diff(
    run_id: str,
    path: FilePath,
    request: Request,
    response: Response,
    revision: Digest | None = None,
    delivery_message_id: Annotated[str, Query(min_length=1, max_length=200)] | None = None,
    checkpoint_id: Annotated[str, Query(min_length=1, max_length=200)] | None = None,
    view: ChangeView | None = None,
    document_id: DocumentId | None = None,
    offset: Offset = 0,
) -> FileChangePreview:
    check_page(view, document_id, offset)
    response.headers["Cache-Control"] = "no-store"
    return await RunChangeViews(request.app.state.artifacts).diff(
        run_id,
        path,
        revision,
        delivery_message_id,
        checkpoint=(checkpoint_store(request), checkpoint_id)
        if checkpoint_id is not None
        else None,
        documents=request.app.state.change_documents,
        view=view,
        document_id=document_id,
        offset=offset,
    )
