"""Explicit package plans, installation jobs, and plugin activation resources."""

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.runtime.execution.api.plugins import PluginService
from zeekagent.domain.installations import (
    ImportPlanCreate,
    InstallationExecute,
    InstallationPlan,
    Plugin,
    PluginPage,
    PluginPatch,
)
from zeekagent.domain.jobs import JobAccepted
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED,
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)
from zeekagent.service.internal.application.installation_plans import (
    InstallationPlanService,
)

router = APIRouter(prefix="/api/v1", tags=["Plugins"])


@router.post(
    "/skills/import-plans",
    operation_id="planSkillImport",
    status_code=201,
    response_model=InstallationPlan,
    openapi_extra=IDEMPOTENT,
)
async def skill_import(
    body: ImportPlanCreate, request: Request, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(await request.app.state.installation_plans.create("skill", body, key))


@router.post(
    "/plugins/import-plans",
    operation_id="planPluginImport",
    status_code=201,
    response_model=InstallationPlan,
    openapi_extra=IDEMPOTENT,
)
async def plugin_import(
    body: ImportPlanCreate, request: Request, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(await request.app.state.installation_plans.create("plugin", body, key))


@router.get("/installation-plans/{plan_id}", operation_id="getInstallationPlan")
async def plan(plan_id: str, request: Request, response: Response) -> InstallationPlan:
    service: InstallationPlanService = request.app.state.installation_plans
    result = await service.get(plan_id)
    response.headers["ETag"] = f'"{result.version}"'
    return result


@router.post(
    "/installation-plans/{plan_id}/execute",
    operation_id="executeInstallationPlan",
    response_model=JobAccepted,
    status_code=202,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def execute(
    plan_id: str,
    body: InstallationExecute,
    request: Request,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    result = await request.app.state.installation_plans.execute(plan_id, body, version, key)
    if request.app.state.job_dispatcher is not None:
        request.app.state.job_dispatcher.notify()
    return mutation_response(result)


@router.get("/plugins", operation_id="listPlugins")
async def plugins(request: Request, page: Paging, workspace_id: str | None = None) -> PluginPage:
    service: PluginService = request.app.state.plugins
    return await service.list(
        workspace_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.get("/plugins/{plugin_id}", operation_id="getPlugin")
async def plugin(plugin_id: str, request: Request, response: Response) -> Plugin:
    service: PluginService = request.app.state.plugins
    result = await service.get(plugin_id)
    response.headers["ETag"] = f'"{result.version}"'
    return result


@router.patch(
    "/plugins/{plugin_id}",
    operation_id="patchPlugin",
    response_model=Plugin,
    openapi_extra=VERSIONED,
)
async def change(
    plugin_id: str, body: PluginPatch, request: Request, version: ResourceVersion
) -> JSONResponse:
    return mutation_response(await request.app.state.plugins.change(plugin_id, body, version))


@router.delete(
    "/plugins/{plugin_id}", operation_id="deletePlugin", status_code=204, openapi_extra=VERSIONED
)
async def delete(plugin_id: str, request: Request, version: ResourceVersion) -> Response:
    await request.app.state.plugins.change(plugin_id, None, version)
    return Response(status_code=204)
