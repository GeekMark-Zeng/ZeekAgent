"""Discover native SDK model listings without inventing execution capabilities."""

from typing import Any

import httpx2
from pydantic import AwareDatetime, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import JobResult, ModelDiscoveryJobResult
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.providers import DiscoveredModel, ModelDiscover, Provider
from zeekagent.modules.capabilities.models.api.cloudflare_models import discover_cloudflare_models
from zeekagent.modules.capabilities.models.api.model_metadata import (
    anthropic_catalog,
    enrich_model_metadata,
)
from zeekagent.modules.capabilities.models.api.provider_clients import provider_clients
from zeekagent.modules.capabilities.models.api.sdk_discovery import discover_sdk_models
from zeekagent.modules.contracts.api.provider_identity import activation_digest
from zeekagent.modules.execution.internal.application.providers import ProviderService
from zeekagent.modules.execution.internal.runtime.policy import ModelTargetPolicy
from zeekagent.modules.storage.api.discovery_tables import discoveries
from zeekagent.modules.storage.api.job_tables import jobs
from zeekagent.modules.storage.api.jobs import JobLease, JobService
from zeekagent.modules.storage.api.transactions import MutationResult, Transaction


class DiscoveryPayload(StrictModel):
    provider_id: str
    provider: Provider


_creation_time = TypeAdapter(AwareDatetime)


def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, dict) else getattr(value, name, None)


def _provider_metadata(value: Any, integration_id: str | None) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    capacity_field = {
        "chatgroq": "context_window",
        "chatmistralai": "max_context_length",
        "chatopenrouter": "context_length",
    }.get(integration_id or "")
    capacity = _field(value, capacity_field) if capacity_field else None
    if type(capacity) is int and capacity > 0:
        fields.update(context_window_tokens=capacity, context_window_kind="shared")
    if integration_id == "chatmistralai":
        capabilities = _field(value, "capabilities")
        for target, source in (("vision", "vision"), ("tool_calling", "function_calling")):
            supported = _field(capabilities, source)
            if isinstance(supported, bool):
                fields[target] = supported
    if integration_id == "chatopenrouter":
        output = _field(_field(value, "top_provider"), "max_completion_tokens")
        if type(output) is int and output > 0:
            fields["max_output_tokens"] = output
        architecture = _field(value, "architecture")
        for direction in ("input", "output"):
            modalities = _field(architecture, direction + "_modalities")
            if isinstance(modalities, list) and all(isinstance(item, str) for item in modalities):
                fields[direction + "_modalities"] = modalities
        if "input_modalities" in fields:
            fields["vision"] = "image" in fields["input_modalities"]
        supported = _field(value, "supported_parameters")
        if isinstance(supported, list) and all(isinstance(item, str) for item in supported):
            fields.update(
                tool_calling="tools" in supported,
                structured_output="structured_outputs" in supported,
                reasoning=bool({"reasoning", "reasoning_effort"}.intersection(supported)),
            )
    return fields


def observed_model(value: Any, protocol: str, integration_id: str | None = None) -> DiscoveredModel:
    name = _field(value, "id")
    if not isinstance(name, str) or not name:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "The provider returned an invalid model identifier.",
            503,
        )
    fields: dict[str, Any] = {
        "kind": "discovered",
        "name": name,
        **_provider_metadata(value, integration_id),
    }
    created = _field(value, "created_at")
    if created is None:
        created = _field(value, "created")
    if created is not None and not isinstance(created, bool):
        try:
            fields["created_at"] = _creation_time.validate_python(created)
        except ValidationError:
            # Optional catalog metadata must not invalidate an otherwise usable model ID.
            pass
    if protocol == "anthropic_messages":
        fields["display_name"] = _field(value, "display_name")
        for target, source in [
            ("max_input_tokens", "max_input_tokens"),
            ("max_output_tokens", "max_tokens"),
        ]:
            number = _field(value, source)
            if isinstance(number, int) and not isinstance(number, bool) and number > 0:
                fields[target] = number
        capabilities = _field(value, "capabilities")
        for target, source in [
            ("vision", "image_input"),
            ("structured_output", "structured_outputs"),
            ("reasoning", "thinking"),
        ]:
            supported = _field(_field(capabilities, source), "supported")
            if isinstance(supported, bool):
                fields[target] = supported
        effort = _field(capabilities, "effort")
        if _field(effort, "supported") is True:
            fields["reasoning_effort_levels"] = [
                level
                for level in ("low", "medium", "high", "xhigh", "max")
                if _field(_field(effort, level), "supported") is True
            ]
    return DiscoveredModel.model_validate(fields)


class ModelDiscovery:
    def __init__(
        self,
        providers: ProviderService,
        jobs_service: JobService,
        settings: AppSettings,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.providers = providers
        self.jobs = jobs_service
        self.settings = settings
        self.transport = transport
        self.policy = ModelTargetPolicy(jobs_service.database, settings)

    async def accept(self, provider_id: str, request: ModelDiscover, key: str) -> MutationResult:
        path = f"/api/v1/providers/{provider_id}/models/discover"
        semantics = request.model_dump(mode="json")
        replay = await self.jobs.database.replay("POST", path, key, semantics)
        if replay is not None:
            return replay
        provider = await self.providers.get(provider_id)
        if not provider.enabled:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Enable this provider before discovering its models.",
                403,
            )
        if provider.definition.azure_openai is not None:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "Azure deployment discovery requires management access; "
                "configure deployment names explicitly.",
                422,
            )
        if provider.definition.oci is not None:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "OCI catalog access requires a separate control-plane endpoint; "
                "configure model IDs explicitly.",
                422,
            )
        if provider.definition.kalibr is not None or provider.definition.spendguard is not None:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "Wrapper model targets are configured references, not a remote model catalog.",
                422,
            )
        if (
            provider.definition.watsonx is not None
            and provider.definition.watsonx.mode == "deployment"
        ):
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "Watsonx deployment IDs must be configured explicitly.",
                422,
            )
        if provider.definition.protocol == "contextual_generate":
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "Contextual Generate does not expose model discovery; "
                "configure model names explicitly.",
                422,
            )
        if provider.definition.protocol == "runpod_jobs":
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "RunPod job endpoints do not list models; configure endpoint IDs explicitly.",
                422,
            )
        if provider.definition.protocol == "kinetica_sql":
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "Kinetica SQLAssist does not expose model discovery; "
                "configure profiles explicitly.",
                422,
            )
        payload = DiscoveryPayload(provider_id=provider_id, provider=provider)
        if provider.definition.bedrock is not None:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "Bedrock model discovery requires separate control-plane access; "
                "configure model IDs explicitly.",
                422,
            )
        if provider.definition.vertex is not None:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "Vertex model discovery requires separate catalog or management access; "
                "configure publisher models explicitly.",
                422,
            )
        return await self.jobs.enqueue(
            "model_discovery",
            path,
            key,
            semantics,
            payload.model_dump(mode="json"),
            recovery_policy="restart",
        )

    async def execute(self, lease: JobLease) -> ModelDiscoveryJobResult:
        payload = DiscoveryPayload.model_validate(lease.payload)
        provider = payload.provider

        async def authorize() -> None:
            await self.policy.authorize_provider(provider)

        models = {}
        cursors = set()
        async with provider_clients(
            provider.definition,
            provider.source.scope_id,
            self.providers.credentials,
            authorize,
            transport=self.transport,
            timeout_seconds=self.settings.limits.tool_timeout_seconds,
            max_response_bytes=self.settings.max_request_bytes,
            discovery=True,
            data_dir=self.settings.data_dir,
        ) as clients:
            page = None
            if provider.definition.cloudflare is not None:
                assert clients.http is not None
                models = await discover_cloudflare_models(provider.definition, clients.http)
            elif provider.definition.protocol == "anthropic_messages":
                assert clients.http is not None
                async for entry in anthropic_catalog(provider.definition, clients.http):
                    observed = observed_model(
                        entry, "anthropic_messages", provider.definition.integration_id
                    )
                    models[observed.name] = observed
            elif provider.definition.protocol in {
                "google_genai",
                "ollama_chat",
                "cohere_chat",
                "watsonx_chat",
                "apple_foundation",
            } or provider.definition.integration_id in {"chatwriter", "chatseekrflow"}:
                assert clients.http is not None
                models = await discover_sdk_models(
                    provider.definition,
                    self.settings.data_dir,
                    clients.http,
                    authorize,
                    self.settings.limits.tool_timeout_seconds,
                )
            else:
                page = await clients.async_.models.list()
            while page is not None:
                for value in page.data:
                    observed = observed_model(
                        value, provider.definition.protocol, provider.definition.integration_id
                    )
                    models[observed.name] = observed
                if not page.has_next_page():
                    break
                marker = tuple(getattr(value, "id", None) for value in page.data)
                if marker in cursors:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Provider discovery repeated a pagination cursor.",
                        409,
                    )
                cursors.add(marker)
                page = await page.get_next_page()
        models = await enrich_model_metadata(models, provider.definition, self.settings.data_dir)
        unknown = sum(
            any(
                getattr(model, field) is None
                for field in (
                    "context_window_tokens",
                    "max_output_tokens",
                    "vision",
                    "tool_calling",
                    "structured_output",
                )
            )
            for model in models.values()
        )
        diagnostics = (
            [
                Diagnostic(
                    code="model_capabilities_incomplete",
                    message=(
                        "Discovered models with unknown capabilities require explicit "
                        "execution profiles."
                    ),
                    severity="info",
                    details={"model_count": unknown},
                )
            ]
            if unknown
            else []
        )
        return ModelDiscoveryJobResult(
            provider_id=provider.id,
            models=[models[name] for name in sorted(models)],
            diagnostics=diagnostics,
        )

    async def publish(self, transaction: Transaction, lease: JobLease, result: JobResult) -> None:
        if not isinstance(result, ModelDiscoveryJobResult):
            raise ServiceError(
                ErrorCode.INTERNAL_ERROR, "Discovery returned a different job result kind.", 500
            )
        payload = DiscoveryPayload.model_validate(lease.payload)
        ordinal = await transaction.connection.scalar(
            select(jobs.c.ordinal).where(jobs.c.id == lease.job.id)
        )
        statement = insert(discoveries).values(
            provider_id=result.provider_id,
            target_digest=activation_digest(
                payload.provider.definition, payload.provider.source.scope_id
            ),
            job_ordinal=ordinal,
            result_json=result.model_dump(mode="json"),
        )
        await transaction.connection.execute(
            statement.on_conflict_do_update(
                index_elements=[discoveries.c.provider_id],
                set_={
                    name: getattr(statement.excluded, name)
                    for name in ("target_digest", "job_ordinal", "result_json")
                },
                where=discoveries.c.job_ordinal < statement.excluded.job_ordinal,
            )
        )
