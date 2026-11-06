"""Scope-validated SSE subscriptions with native EventSource reconnection semantics."""

from typing import Annotated

from fastapi import APIRouter, Header, Request, Response

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.service.internal.api.dependencies import Resources
from zeekagent.modules.service.internal.api.event_stream import (
    BoundedEventSourceResponse,
    event_bytes,
)
from zeekagent.modules.storage.api.event_log import EventLog, EventScope

router = APIRouter(prefix="/api/v1", tags=["Events"])


def selected_cursor(request: Request, after: str | None, last_event_id: str | None) -> str | None:
    for name in ("session_id", "run_id", "after", "exclude_deltas"):
        if len(request.query_params.getlist(name)) > 1:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Event parameters cannot be repeated.")
    if len(request.headers.getlist("Last-Event-ID")) > 1:
        raise ServiceError(ErrorCode.INVALID_REQUEST, "Only one Last-Event-ID is allowed.")
    return last_event_id if last_event_id else after


@router.get(
    "/events",
    operation_id="streamEvents",
    response_class=Response,
    response_model=None,
    description=(
        "Subscribe to committed service events, or one session or run. "
        "A nonempty Last-Event-ID takes precedence over after. "
        "Without a cursor, run subscriptions replay retained events; other scopes start now. "
        "Set exclude_deltas=true for status-only observation. The signed cursor binds this filter; "
        "start a fresh subscription before reloading state when changing it. "
        "Complete run streams remain unchanged. "
        "Invalid or expired cursors are rejected before streaming headers are sent."
    ),
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def stream_events(
    request: Request,
    resources: Resources,
    session_id: str | None = None,
    run_id: str | None = None,
    after: str | None = None,
    exclude_deltas: bool = False,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> BoundedEventSourceResponse:
    scope = EventScope(session_id=session_id, run_id=run_id, exclude_deltas=exclude_deltas)
    cursor = selected_cursor(request, after, last_event_id)
    if session_id is not None:
        await resources.get_session(session_id)
    if run_id is not None:
        await request.app.state.runs.get(run_id)
    log: EventLog = request.app.state.events
    cursor = await log.start(
        scope, cursor=cursor, initial="replay" if run_id is not None else "tail"
    )
    settings = request.app.state.settings.events
    return BoundedEventSourceResponse(
        event_bytes(log, scope, cursor, heartbeat_seconds=settings.heartbeat_seconds),
        send_timeout_seconds=settings.send_timeout_seconds,
    )
