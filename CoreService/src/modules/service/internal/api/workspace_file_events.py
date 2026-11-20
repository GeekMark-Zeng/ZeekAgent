"""Scoped file invalidation notifications, independent of execution/checkpoint history."""

import asyncio
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing
from pathlib import Path

from anyio import CancelScope
from fastapi import APIRouter, Request, Response
from fastapi.sse import format_sse_event

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import canonical_json, new_id, utc_now
from zeekagent.modules.capabilities.files.api.workspace_file_watch import WorkspaceFileWatch
from zeekagent.modules.capabilities.files.api.workspace_locations import directory_status
from zeekagent.modules.service.internal.api.event_stream import BoundedEventSourceResponse
from zeekagent.modules.storage.api.resource_scope import require_workspace
from zeekagent.modules.storage.api.transactions import Database

router = APIRouter(prefix="/api/v1", tags=["Changes"])


async def file_events(
    database: Database, identifier: str, watch: WorkspaceFileWatch
) -> AsyncGenerator[bytes, None]:
    stop = asyncio.Event()
    sequence = 0
    checked = heartbeat = time.monotonic()
    stream = watch.batches(stop)
    try:
        async with aclosing(stream):
            async for changed in stream:
                now = time.monotonic()
                if changed or sequence == 0 or now - checked >= 5:
                    # ASGI disconnect uses level cancellation. Finish the bounded read
                    # and return its connection before the next stream cancellation point.
                    with CancelScope(shield=True):
                        async with database.engine.connect() as connection:
                            row = await require_workspace(connection, identifier)
                    if (
                        row["canonical_root"] != str(watch.files.root)
                        or (row["root_identity"]["device"], row["root_identity"]["inode"])
                        != watch.files.root_identity
                    ):
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT, "The workspace changed.", 409
                        )
                    checked = now
                if sequence == 0 or changed:
                    sequence += 1
                    event_type = (
                        "workspace.watch_ready" if sequence == 1 else "workspace.files_changed"
                    )
                    yield format_sse_event(
                        id=new_id("file_event"),
                        event=event_type,
                        data_str=canonical_json(
                            {
                                "event_id": new_id("file_notification"),
                                "sequence": sequence,
                                "type": event_type,
                                "timestamp": utc_now().isoformat(),
                                "payload": {"workspace_id": identifier},
                            }
                        ),
                    )
                    heartbeat = now
                elif now - heartbeat >= 15:
                    yield format_sse_event(comment="keep-alive")
                    heartbeat = now
    finally:
        stop.set()


@router.get(
    "/workspaces/{workspace_id}/file-events",
    operation_id="streamWorkspaceFileEvents",
    summary="Observe actual workspace file changes",
    description="Read-only filesystem notifications for a registered workspace and relevant Git "
    "metadata. The first workspace.watch_ready event means observation is active; subsequent "
    "workspace.files_changed events invalidate views. No file contents or paths are transmitted. "
    "Notifications are not execution history and are not replayable; reconnect requires "
    "a fresh view.",
    response_class=Response,
    response_model=None,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def stream_workspace_files(workspace_id: str, request: Request) -> BoundedEventSourceResponse:
    database = request.app.state.connections.business
    async with database.engine.connect() as connection:
        row = await require_workspace(connection, workspace_id)
    root = Path(row["canonical_root"])
    if await directory_status(root, row["root_identity"]) != "available":
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The workspace is unavailable.", 409)
    watch = await asyncio.to_thread(WorkspaceFileWatch, root)
    if watch.files.root_identity != (row["root_identity"]["device"], row["root_identity"]["inode"]):
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The workspace changed.", 409)
    return BoundedEventSourceResponse(file_events(database, workspace_id, watch))
