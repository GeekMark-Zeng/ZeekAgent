"""Service status endpoints resolve their owner from the current request."""

from fastapi import Request

from zeekagent import __version__
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Capabilities, Diagnostic, Health


async def health(request: Request) -> Health:
    state = request.app.state
    if not state.accepting_requests:
        return Health(
            status="unavailable",
            service_version=__version__,
            storage="ready" if await state.connections.ready() else "unavailable",
            diagnostics=[
                Diagnostic(
                    code="service_unavailable",
                    message="The service is starting or stopping.",
                    severity="warning",
                )
            ],
        )
    ready = await state.connections.ready()
    configuration_diagnostics = getattr(getattr(state, "providers", None), "diagnostics", [])
    configuration_diagnostics = [
        *configuration_diagnostics,
        *getattr(getattr(state, "agents", None), "diagnostics", []),
        *getattr(getattr(state, "skills", None), "diagnostics", []),
        *getattr(getattr(state, "workflows", None), "diagnostics", []),
        *getattr(getattr(getattr(state, "workflows", None), "catalog", None), "diagnostics", []),
        *getattr(getattr(state, "mcp_servers", None), "diagnostics", []),
        *getattr(getattr(getattr(state, "mcp_servers", None), "catalog", None), "diagnostics", []),
        *getattr(getattr(getattr(state, "agents", None), "catalog", None), "diagnostics", []),
        *getattr(getattr(state, "container_runtime", None), "diagnostics", []),
        *getattr(getattr(getattr(state, "skills", None), "catalog", None), "diagnostics", []),
    ]
    return Health(
        status=("degraded" if configuration_diagnostics else "ok") if ready else "unavailable",
        service_version=__version__,
        storage="ready" if ready else "unavailable",
        diagnostics=(
            []
            if ready
            else [
                Diagnostic(
                    code="storage_unavailable",
                    message="Storage is unavailable.",
                    severity="error",
                ),
            ]
        )
        + configuration_diagnostics,
    )


async def capabilities(request: Request) -> Capabilities:
    app = request.app
    state = app.state
    return Capabilities(
        workflow_node_types=["agent", "branch", "approval", "mcp_tool", "subgraph"]
        if state.executor_enabled
        else [],
        execution_backends=(
            ["trusted_local", "isolated"]
            if getattr(getattr(state, "container_runtime", None), "available", False)
            else ["trusted_local"]
        )
        if state.executor_enabled
        else [],
        limits=state.settings.limits,
        implemented_operations=sorted(
            operation["operationId"]
            for path in app.openapi()["paths"].values()
            for method, operation in path.items()
            if method in {"get", "post", "patch", "put", "delete", "head", "options"}
            and "operationId" in operation
        ),
        diagnostics=[
            Diagnostic(
                code="implementation_in_progress",
                message="Only the listed operations are implemented in this release.",
                severity="info",
            ),
            *getattr(getattr(state, "providers", None), "diagnostics", []),
            *getattr(getattr(state, "container_runtime", None), "diagnostics", []),
        ],
    )


async def ready(request: Request) -> dict[str, str]:
    if not await request.app.state.connections.ready():
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "Storage is not ready.", 503, retryable=True
        )
    return {"status": "ready"}
