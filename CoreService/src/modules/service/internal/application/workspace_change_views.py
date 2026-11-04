"""Read workspace files and changes after registration, identity and lifecycle checks."""

from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from zeekagent.domain.change_views import (
    ChangeView,
    FileChangePreview,
    GitChangeArea,
    WorkspaceGitChanges,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.api.git_change_views import GitChangeReader, changed
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.files.api.workspace_locations import directory_status
from zeekagent.modules.execution.api.working_copies import owned_thread
from zeekagent.modules.storage.api.change_documents import ChangeDocuments
from zeekagent.modules.storage.api.change_view_diffs import text_preview
from zeekagent.modules.storage.api.resource_scope import require_workspace
from zeekagent.modules.storage.api.transactions import Database

T = TypeVar("T")


async def read_workspace[T](
    database: Database, identifier: str, query: Callable[[ReadOnlyFiles, CaptureControl], T]
) -> T:
    async with database.engine.connect() as connection:
        row = await require_workspace(connection, identifier)
    root, expected = Path(row["canonical_root"]), row["root_identity"]
    if await directory_status(root, expected) != "available":
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The workspace directory is unavailable or changed.", 409
        )
    control = CaptureControl(15)

    def execute() -> T:
        files = ReadOnlyFiles(root)
        if files.root_identity != (expected["device"], expected["inode"]):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The workspace directory changed.", 409
            )
        return query(files, control)

    try:
        result = await owned_thread(execute, control)
    except (OSError, UnicodeError, ValueError) as error:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "The workspace could not be read. Refresh and try again.",
            503,
            retryable=True,
        ) from error
    async with database.engine.connect() as connection:
        current = await require_workspace(connection, identifier)
        if (
            current["canonical_root"] != row["canonical_root"]
            or current["root_identity"] != expected
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The workspace registration changed.", 409
            )
    return result


class WorkspaceChangeViews:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def read(
        self, identifier: str, query: Callable[[GitChangeReader, CaptureControl], T]
    ) -> T:
        return await read_workspace(
            self.database,
            identifier,
            lambda files, control: query(GitChangeReader(files, text_preview), control),
        )

    async def overview(
        self, identifier: str, limit: int, offset: int, revision: str | None
    ) -> WorkspaceGitChanges:
        value = await self.read(identifier, lambda reader, control: reader.overview(control))
        result = WorkspaceGitChanges(
            workspace_id=identifier,
            state="ready" if value else "not_repository",
            checked_at=utc_now(),
        )
        if value is None:
            if revision is not None:
                raise changed()
            return result
        files, current, head, branch = value
        if revision is not None and current != revision:
            raise changed()
        result.head, result.branch, result.revision = head or None, branch, current
        result.files, result.total = files[offset : offset + limit], len(files)
        result.next_offset = offset + limit if offset + limit < len(files) else None
        return result

    async def diff(
        self,
        identifier: str,
        path: str,
        area: GitChangeArea,
        revision: str | None,
        *,
        documents: ChangeDocuments | None = None,
        view: ChangeView | None = None,
        document_id: str | None = None,
        offset: int = 0,
    ) -> FileChangePreview:
        def capture(reader: GitChangeReader, control: CaptureControl) -> FileChangePreview:
            scope = ("git", identifier, str(reader.files.root_identity), path, area, revision)
            if view and documents:
                if document_id:
                    return documents.read(scope, document_id, view, offset)
                return reader.diff(
                    path,
                    area,
                    revision,
                    control,
                    lambda meta, left, right, spans: documents.open(
                        scope, view, meta, left, right, spans
                    ),
                )
            return reader.diff(path, area, revision, control)

        return await self.read(identifier, capture)
