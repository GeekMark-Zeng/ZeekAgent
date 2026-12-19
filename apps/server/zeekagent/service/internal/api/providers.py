"""Provider source management and read-only model catalog endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.execution.api.model_discovery import ModelDiscovery
from zeekagent.adapters.engines.langgraph.execution.api.provider_tests import ProviderTests
from zeekagent.adapters.engines.runtime.execution.api.provider_scope_migration import (
    ProviderScopeMigrationService,
)
from zeekagent.adapters.engines.runtime.execution.api.providers import ProviderService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import JobAccepted
from zeekagent.domain.provider_integrations import (
    ProviderIntegration,
    ProviderIntegrationCatalog,
    builtin_integration,
    builtin_integrations,
)
from zeekagent.domain.provider_migration import (
    ProviderScopeMigration,
    ProviderScopeMigrationResult,
    ProviderScopePreview,
    ProviderScopeTarget,
)
from zeekagent.domain.providers import (
    ModelDiscover,
    ModelPage,
    Provider,
    ProviderCreate,
    ProviderPage,
    ProviderPatch,
    ProviderTest,
)
from zeekagent.domain.serialization import content_digest
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED,
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Providers"])


def provider_service(request: Request) -> ProviderService:
    service: ProviderService = request.app.state.providers
    return service


Providers = Annotated[ProviderService, Depends(provider_service)]


@router.get("/provider-integrations", operation_id="listProviderIntegrations")
async def list_integrations(response: Response) -> ProviderIntegrationCatalog:
    catalog = builtin_integrations()
    response.headers["ETag"] = f'"{content_digest(catalog.model_dump(mode="json"))}"'
    return catalog


@router.get("/provider-integrations/{integration_id}", operation_id="getProviderIntegration")
async def get_integration(integration_id: str, response: Response) -> ProviderIntegration:
    integration = builtin_integration(integration_id)
    if integration is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Provider integration not found.", 404)
    response.headers["ETag"] = f'"{content_digest(integration.model_dump(mode="json"))}"'
    return integration


@router.post(
    "/providers/{provider_id}/models/discover",
    operation_id="discoverProviderModels",
    status_code=202,
    response_model=JobAccepted,
    openapi_extra=IDEMPOTENT,
)
async def discover_models(
    provider_id: str, body: ModelDiscover, request: Request, key: IdempotencyKey
) -> JSONResponse:
    dispatcher = request.app.state.job_dispatcher
    if dispatcher is None or dispatcher.stopping:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The background job executor is not running.", 503
        )
    service: ModelDiscovery = request.app.state.model_discovery
    result = await service.accept(provider_id, body, key)
    dispatcher.notify()
    return mutation_response(result)


@router.post(
    "/providers/{provider_id}/tests",
    operation_id="testProvider",
    status_code=202,
    response_model=JobAccepted,
    openapi_extra=IDEMPOTENT,
)
async def test_provider(
    provider_id: str, body: ProviderTest, request: Request, key: IdempotencyKey
) -> JSONResponse:
    dispatcher = request.app.state.job_dispatcher
    if dispatcher is None or dispatcher.stopping:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The background job executor is not running.", 503
        )
    service: ProviderTests = request.app.state.provider_tests
    result = await service.accept(provider_id, body, key)
    dispatcher.notify()
    return mutation_response(result)


@router.get("/providers", operation_id="listProviders")
async def list_providers(
    service: Providers, page: Paging, workspace_id: str | None = None
) -> ProviderPage:
    return await service.list(
        workspace_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.post(
    "/providers",
    operation_id="createProvider",
    response_model=Provider,
    status_code=201,
    openapi_extra=IDEMPOTENT,
)
async def create_provider(
    body: ProviderCreate, service: Providers, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(await service.create(body, key))


@router.get("/providers/{provider_id}", operation_id="getProvider")
async def get_provider(provider_id: str, service: Providers, response: Response) -> Provider:
    resource = await service.get(provider_id)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.patch(
    "/providers/{provider_id}",
    operation_id="patchProvider",
    response_model=Provider,
    openapi_extra=VERSIONED,
)
async def patch_provider(
    provider_id: str, body: ProviderPatch, service: Providers, version: ResourceVersion
) -> JSONResponse:
    return mutation_response(await service.patch(provider_id, body, version))


@router.delete(
    "/providers/{provider_id}",
    operation_id="deleteProvider",
    status_code=204,
    openapi_extra=VERSIONED,
)
async def delete_provider(
    provider_id: str, service: Providers, version: ResourceVersion
) -> Response:
    await service.delete(provider_id, version)
    return Response(status_code=204)


@router.post(
    "/providers/{provider_id}/scope-preview",
    operation_id="previewProviderScopeMigration",
    response_model=ProviderScopePreview,
    openapi_extra=VERSIONED,
)
async def preview_scope_migration(
    provider_id: str, body: ProviderScopeTarget, service: Providers, version: ResourceVersion
) -> ProviderScopePreview:
    return await ProviderScopeMigrationService(service).preview(provider_id, body, version)


@router.post(
    "/providers/{provider_id}/scope",
    operation_id="migrateProviderScope",
    response_model=ProviderScopeMigrationResult,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def migrate_scope(
    provider_id: str,
    body: ProviderScopeMigration,
    service: Providers,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(
        await ProviderScopeMigrationService(service).migrate(provider_id, body, version, key)
    )


@router.get("/providers/{provider_id}/models", operation_id="listProviderModels")
async def list_models(provider_id: str, service: Providers, page: Paging) -> ModelPage:
    return await service.models(
        provider_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )
