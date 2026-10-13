"""Transport dependencies with documented error and version semantics."""

from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Query, Request
from fastapi.responses import JSONResponse

from zeekagent.application.history import HistoryService
from zeekagent.application.resources import ResourceService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.persistence.transactions import Database, MutationResult, expected_version

IDEMPOTENT: dict[str, Any] = {
    "parameters": [
        {
            "name": "Idempotency-Key",
            "in": "header",
            "required": True,
            "schema": {"type": "string", "minLength": 1, "maxLength": 200},
            "description": "Stable key for retries of the same mutation.",
        }
    ]
}
VERSIONED: dict[str, Any] = {
    "parameters": [
        {
            "name": "If-Match",
            "in": "header",
            "required": True,
            "schema": {"type": "string", "pattern": '^"[1-9][0-9]*"$'},
            "description": "Strong ETag of the resource being modified.",
        }
    ]
}
VERSIONED_IDEMPOTENT: dict[str, Any] = {
    "parameters": [*IDEMPOTENT["parameters"], *VERSIONED["parameters"]]
}


def database(request: Request) -> Database:
    value: Database | None = request.app.state.connections.business
    if value is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "Storage is not ready.", 503, retryable=True
        )
    return value


def resources(request: Request, store: Annotated[Database, Depends(database)]) -> ResourceService:
    return ResourceService(
        store,
        request.app.state.working_copies.allocate,
        verify_agent=request.app.state.agents.validate_main,
        default_mode=request.app.state.settings_service.default_agent,
    )


def history(store: Annotated[Database, Depends(database)]) -> HistoryService:
    return HistoryService(store)


def idempotency_key(request: Request) -> str:
    keys = request.headers.getlist("Idempotency-Key")
    if len(keys) != 1 or not keys[0].strip() or len(keys[0]) > 200:
        raise ServiceError(ErrorCode.INVALID_REQUEST, "A valid Idempotency-Key is required.")
    return keys[0]


def resource_version(request: Request) -> int:
    values = request.headers.getlist("If-Match")
    if len(values) > 1:
        raise ServiceError(ErrorCode.INVALID_REQUEST, "Only one resource ETag is allowed.")
    return expected_version(values[0] if values else None)


@dataclass(frozen=True)
class Pagination:
    limit: int
    cursor: str | None
    snapshot_cursor: str | None


def pagination(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
    snapshot_cursor: str | None = None,
) -> Pagination:
    return Pagination(limit, cursor, snapshot_cursor)


def mutation_response(result: MutationResult) -> JSONResponse:
    return JSONResponse(result.body, status_code=result.status_code, headers=result.headers)


Resources = Annotated[ResourceService, Depends(resources)]
History = Annotated[HistoryService, Depends(history)]
Paging = Annotated[Pagination, Depends(pagination)]
IdempotencyKey = Annotated[str, Depends(idempotency_key)]
ResourceVersion = Annotated[int, Depends(resource_version)]
