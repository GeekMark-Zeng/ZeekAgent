"""Settings management preserves source ownership, ETags, and explicit restart diagnostics."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.domain.settings import (
    EffectiveConfiguration,
    ServiceSettings,
    SettingsPatch,
    WorkspaceConfigurationPatch,
)
from zeekagent.modules.service.internal.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    ResourceVersion,
    mutation_response,
)
from zeekagent.modules.service.internal.application.settings import SettingsService

router = APIRouter(prefix="/api/v1", tags=["Configuration"])


def service(request: Request) -> SettingsService:
    value: SettingsService = request.app.state.settings_service
    return value


Settings = Annotated[SettingsService, Depends(service)]


@router.get("/service/settings", operation_id="getServiceSettings")
async def read_service(service: Settings, response: Response) -> ServiceSettings:
    result = await service.get(None)
    assert isinstance(result, ServiceSettings)
    response.headers["ETag"] = f'"{result.version}"'
    return result


@router.patch(
    "/service/settings",
    operation_id="patchServiceSettings",
    response_model=ServiceSettings,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def change_service(
    body: SettingsPatch, service: Settings, version: ResourceVersion, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(await service.patch(None, body, version, key))


@router.get("/workspaces/{workspace_id}/configuration", operation_id="getWorkspaceConfiguration")
async def read_workspace(
    workspace_id: str, service: Settings, response: Response
) -> EffectiveConfiguration:
    result = await service.get(workspace_id)
    assert isinstance(result, EffectiveConfiguration)
    response.headers["ETag"] = f'"{result.version}"'
    return result


@router.patch(
    "/workspaces/{workspace_id}/configuration",
    operation_id="patchWorkspaceConfiguration",
    response_model=EffectiveConfiguration,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def change_workspace(
    workspace_id: str,
    body: WorkspaceConfigurationPatch,
    service: Settings,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(await service.patch(workspace_id, body, version, key))
