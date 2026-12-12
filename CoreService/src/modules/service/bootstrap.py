"""HTTP routes, request policy and a lifecycle adapter for the core runtime."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import httpx2
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import State
from starlette.exceptions import HTTPException

from zeekagent import __version__
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ErrorResponse, ServiceError
from zeekagent.modules.service.internal.api.agent_task_routes import router as agent_tasks_router
from zeekagent.modules.service.internal.api.agents import router as agents_router
from zeekagent.modules.service.internal.api.approvals import router as approvals_router
from zeekagent.modules.service.internal.api.artifacts import router as artifacts_router
from zeekagent.modules.service.internal.api.authorizations import router as authorizations_router
from zeekagent.modules.service.internal.api.browser_hosts import router as browser_hosts_router
from zeekagent.modules.service.internal.api.change_views import router as change_views_router
from zeekagent.modules.service.internal.api.changesets import router as changesets_router
from zeekagent.modules.service.internal.api.commands import router as commands_router
from zeekagent.modules.service.internal.api.contexts import router as contexts_router
from zeekagent.modules.service.internal.api.conversations import router as conversations_router
from zeekagent.modules.service.internal.api.credentials import router as credentials_router
from zeekagent.modules.service.internal.api.development_routes import router as developments_router
from zeekagent.modules.service.internal.api.events import router as events_router
from zeekagent.modules.service.internal.api.execution import router as execution_router
from zeekagent.modules.service.internal.api.exports import router as exports_router
from zeekagent.modules.service.internal.api.forks import router as forks_router
from zeekagent.modules.service.internal.api.git_operations import router as git_operations_router
from zeekagent.modules.service.internal.api.hyperagent import router as hyperagent_router
from zeekagent.modules.service.internal.api.hyperagent import workspace_policy_router
from zeekagent.modules.service.internal.api.installations import router as installations_router
from zeekagent.modules.service.internal.api.jobs import router as jobs_router
from zeekagent.modules.service.internal.api.lifecycle import (
    LifecycleGateMiddleware,
    visible_resources,
)
from zeekagent.modules.service.internal.api.mcp_connections import router as mcp_connections_router
from zeekagent.modules.service.internal.api.mcp_servers import router as mcp_servers_router
from zeekagent.modules.service.internal.api.memories import router as memories_router
from zeekagent.modules.service.internal.api.memory_indexes import router as memory_indexes_router
from zeekagent.modules.service.internal.api.middleware import (
    JSONBodyMiddleware,
    LocalAccessMiddleware,
    apply_transport_headers,
)
from zeekagent.modules.service.internal.api.operations import router as operations_router
from zeekagent.modules.service.internal.api.processes import router as processes_router
from zeekagent.modules.service.internal.api.providers import router as providers_router
from zeekagent.modules.service.internal.api.runs import router as runs_router
from zeekagent.modules.service.internal.api.settings import router as settings_router
from zeekagent.modules.service.internal.api.skills import router as skills_router
from zeekagent.modules.service.internal.api.status import capabilities, health, ready
from zeekagent.modules.service.internal.api.workflow_conversion import (
    router as workflow_conversion_router,
)
from zeekagent.modules.service.internal.api.workflow_debug import router as workflow_debug_router
from zeekagent.modules.service.internal.api.workflows import router as workflows_router
from zeekagent.modules.service.internal.api.working_copies import router as working_copies_router
from zeekagent.modules.service.internal.api.workspace_file_events import (
    router as workspace_file_events_router,
)
from zeekagent.modules.service.internal.api.workspace_locations import (
    router as workspace_locations_router,
)
from zeekagent.modules.service.internal.api.workspace_transfer import (
    router as workspace_transfer_router,
)
from zeekagent.modules.service.internal.runtime.core_runtime import CoreRuntime
from zeekagent.modules.service.internal.runtime.services import RuntimeTransports


def create_app(
    settings: AppSettings | None = None,
    *,
    start_executor: bool = True,
    browser_host_secret: str | None = None,
    model_transport: httpx2.AsyncBaseTransport | None = None,
    gist_transport: httpx.AsyncBaseTransport | None = None,
    web_transport: httpx.AsyncBaseTransport | None = None,
    mcp_transport: httpx2.AsyncBaseTransport | None = None,
    oauth_transport: httpx2.AsyncBaseTransport | None = None,
) -> FastAPI:
    settings = settings or AppSettings.from_environment()
    runtime = CoreRuntime(
        settings,
        start_executor=start_executor,
        browser_host_secret=browser_host_secret,
        transports=RuntimeTransports(
            model=model_transport,
            gist=gist_transport,
            web=web_transport,
            mcp=mcp_transport,
            oauth=oauth_transport,
        ),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with runtime.serve() as services:
            # Starlette wraps the live handles, so shutdown immediately closes admission.
            app.state = State(vars(services))
            yield

    from zeekagent.modules.service.internal.api.openapi import CoreServiceAPI

    app = CoreServiceAPI(
        title="ZeekAgent CoreService",
        version=__version__,
        description="Implemented core service endpoints. See the design documents for V1 scope.",
        lifespan=lifespan,
        dependencies=[Depends(visible_resources)],
        docs_url=None,
        redoc_url=None,
        responses={
            code: {"model": ErrorResponse}
            for code in (400, 403, 404, 409, 410, 412, 413, 415, 422, 428, 429, 500, 503)
        },
    )
    app.state.accepting_requests = False
    app.state.browser_host = runtime.browser_host
    app.state.settings = settings
    app.state.executor_enabled = start_executor
    app.state.connections = runtime.connections
    app.add_middleware(LifecycleGateMiddleware)
    app.add_middleware(JSONBodyMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(LocalAccessMiddleware, settings=settings)

    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError) -> JSONResponse:
        return JSONResponse(
            exc.response(request.state.request_id).model_dump(mode="json"),
            status_code=exc.status_code,
            headers={"X-Request-ID": request.state.request_id},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        error = ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Request validation failed.",
            422,
            details={
                "fields": [
                    {"location": [str(part) for part in item["loc"]], "type": item["type"]}
                    for item in exc.errors()
                ]
            },
        )
        return await service_error(request, error)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        response = await service_error(
            request,
            ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND
                if exc.status_code == 404
                else ErrorCode.INVALID_REQUEST,
                "Resource not found."
                if exc.status_code == 404
                else "The request is not supported.",
                exc.status_code,
            ),
        )
        if exc.status_code == 405:
            for name, value in (exc.headers or {}).items():
                if name.lower() == "allow":
                    response.headers["Allow"] = value
        return response

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        response = await service_error(
            request,
            ServiceError(ErrorCode.INTERNAL_ERROR, "An internal service error occurred.", 500),
        )
        apply_transport_headers(
            response.headers, request.headers, request.state.request_id, settings
        )
        return response

    app.add_api_route(
        "/api/v1/health", health, methods=["GET"], operation_id="getHealth", tags=["Service"]
    )
    app.add_api_route(
        "/api/v1/capabilities",
        capabilities,
        methods=["GET"],
        operation_id="getCapabilities",
        tags=["Service"],
    )
    app.add_api_route("/readyz", ready, methods=["GET"], include_in_schema=False)

    # Match liveness and job polling before lazily resolving unrelated feature routes.
    app.include_router(jobs_router)
    app.include_router(browser_hosts_router)
    app.include_router(conversations_router)
    app.include_router(hyperagent_router)
    app.include_router(workspace_policy_router)
    app.include_router(memory_indexes_router)
    app.include_router(commands_router)
    app.include_router(forks_router)
    app.include_router(git_operations_router)
    app.include_router(credentials_router)
    app.include_router(events_router)
    app.include_router(runs_router)
    app.include_router(developments_router)
    app.include_router(execution_router)
    app.include_router(providers_router)
    app.include_router(installations_router)
    app.include_router(artifacts_router)
    app.include_router(memories_router)
    app.include_router(operations_router)
    app.include_router(approvals_router)
    app.include_router(exports_router)
    app.include_router(workspace_transfer_router)
    app.include_router(workspace_locations_router)
    app.include_router(contexts_router)
    app.include_router(workflow_conversion_router)
    app.include_router(workflows_router)
    app.include_router(settings_router)
    app.include_router(workflow_debug_router)
    app.include_router(working_copies_router)
    app.include_router(changesets_router)
    app.include_router(change_views_router)
    app.include_router(workspace_file_events_router)
    app.include_router(processes_router)
    app.include_router(agents_router)
    app.include_router(agent_tasks_router)
    app.include_router(skills_router)
    app.include_router(mcp_servers_router)
    app.include_router(mcp_connections_router)
    app.include_router(authorizations_router)

    return app
