"""Gate storage reclamation and hide resources owned exclusively by deleted sessions."""

from typing import Any

from fastapi import Request
from starlette.types import ASGIApp, Receive, Scope, Send

from zeekagent.adapters.storage.api.resource_visibility import check_target
from zeekagent.domain.errors import ErrorCode, ServiceError


class LifecycleGateMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Event subscriptions are indefinitely long; their records are filtered on every read.
        if (
            scope["type"] != "http"
            or scope.get("path") == "/api/v1/events"
            or (
                scope.get("method") == "GET"
                and str(scope.get("path", "")).startswith("/api/v1/browser-hosts/")
                and str(scope.get("path", "")).endswith("/events")
            )
            or (
                scope.get("method") == "GET"
                and str(scope.get("path", "")).startswith("/api/v1/workspaces/")
                and len(str(scope.get("path", "")).split("/")) == 6
                and str(scope.get("path", "")).endswith("/file-events")
            )
        ):
            # File observers only publish invalidations and recheck workspace visibility.
            # Holding a reader for their lifetime would starve reclamation and new writes.
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "").rstrip("/")
        scope_move = (
            scope.get("method") == "POST"
            and path.startswith("/api/v1/providers/")
            and len(path.split("/")) == 6
            and path.endswith("/scope")
        )
        if scope_move:
            # This handler must acquire its own exclusive maintenance lease before any mutation.
            await self.app(scope, receive, send)
            return
        parts = path.split("/")
        metadata_read = (
            len(parts) == 5
            and parts[1:3] == ["api", "v1"]
            and parts[3] in {"sessions", "workspaces"}
        ) or (
            len(parts) == 6 and parts[1:4] == ["api", "v1", "sessions"] and parts[5] == "activity"
        )
        status_read = scope.get("method") in {"GET", "HEAD"} and (
            path in {"/api/v1/health", "/readyz"}
            or (path.startswith("/api/v1/jobs/") and len(path.split("/")) == 5)
            or metadata_read
        )
        if status_read:
            # Identity and activity reads only inspect durable metadata, never reclaimed files.
            # Their normal visibility checks still reject tombstoned resources.
            # Keep cleanup progress and liveness available while the gate is exclusive.
            await self.app(scope, receive, send)
            return
        database = scope["app"].state.connections.business
        if database is None:
            await self.app(scope, receive, send)
        else:
            control = (
                scope.get("method") in {"GET", "HEAD"}
                or path.endswith(("/cancel", "/stop", "/pause", "/inputs", "/decisions"))
                or (
                    path.startswith("/api/v1/hyperagent/")
                    and path.endswith(("/detach", "/resume", "/execution-settings"))
                )
            )
            async with database.maintenance.use(control=control):
                await self.app(scope, receive, send)


async def visible_resources(request: Request) -> None:
    if request.url.path == "/api/v1/health":
        return
    if not request.app.state.accepting_requests:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The service is not ready.", 503, retryable=True
        )
    if request.url.path == "/api/v1/events":
        # The SSE route validates mutually exclusive/repeated scope parameters first.
        return
    if request.method == "DELETE" and request.url.path.split("/")[-2] in {"sessions", "workspaces"}:
        return  # DELETE has replay and tombstone maintenance semantics.
    parameters: dict[str, Any] = {**request.query_params, **request.path_params}
    if (
        request.url.path in {"/api/v1/sessions", "/api/v1/workspaces"}
        and request.method == "GET"
        and request.query_params.get("deleted") == "true"
    ):
        return
    if request.method in {"POST", "PATCH", "PUT"} and request.headers.get(
        "content-type", ""
    ).startswith("application/json"):
        try:
            body = await request.json()
            if isinstance(body, dict):
                parameters = {**body, **parameters}
        except ValueError:
            return
    database = request.app.state.connections.business
    if database is None:
        raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Storage is unavailable.", 503)
    if not parameters:
        return
    async with database.engine.connect() as connection:
        seen: set[tuple[str, str]] = set()
        for name, identifier in parameters.items():
            if isinstance(identifier, str) and identifier:
                await check_target(connection, name, identifier, seen)
