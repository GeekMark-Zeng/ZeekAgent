"""Builtin integration metadata, separate from configured providers and model capabilities."""

from functools import cache
from importlib.resources import files
from typing import Annotated, Literal

from pydantic import Field

from zeekagent.domain.models import StrictModel
from zeekagent.resources.sdk_catalog import CORE_SDK_ADAPTERS, SDK_ADAPTERS

ProviderProtocol = Literal[
    "openai_chat",
    "openai_responses",
    "anthropic_messages",
    "google_genai",
    "ollama_chat",
    "cohere_chat",
    "contextual_generate",
    "runpod_jobs",
    "kinetica_sql",
    "google_vertex",
    "anthropic_vertex",
    "bedrock_converse",
    "watsonx_chat",
    "oci_chat",
    "oci_deployment",
    "apple_foundation",
    "kalibr_router",
    "spendguard",
]
IntegrationId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,79}$")]
SDKRuntimeRef = Annotated[str, Field(pattern=r"^sdk_[a-f0-9]{64}$")]


class ProviderIntegration(StrictModel):
    id: IntegrationId
    name: str
    built_in: Literal[True] = True
    kind: Literal["native_sdk", "protocol", "alias"]
    package: str
    import_path: str
    documentation_url: str = Field(json_schema_extra={"format": "uri"})
    implementation_status: Literal["available", "pending"]
    supported_protocols: list[ProviderProtocol]
    default_base_urls: dict[ProviderProtocol, str] = Field(default_factory=dict)
    alias_of: IntegrationId | None = None
    constraints: list[str] = Field(default_factory=list)


class ProviderIntegrationCatalog(StrictModel):
    revision: str
    source_url: str = Field(json_schema_extra={"format": "uri"})
    items: list[ProviderIntegration]


@cache
def _catalog() -> ProviderIntegrationCatalog:
    catalog = ProviderIntegrationCatalog.model_validate_json(
        files("zeekagent.resources").joinpath("providers/provider_integrations.json").read_text(encoding="utf-8")
    )
    by_id = {item.id: item for item in catalog.items}
    if len(by_id) != len(catalog.items):
        raise ValueError("Builtin integration identifiers must be unique.")
    for item in catalog.items:
        if item.alias_of is not None and (item.alias_of not in by_id or item.alias_of == item.id):
            raise ValueError("Builtin integration aliases must reference another entry.")
        if (item.implementation_status == "available") != bool(item.supported_protocols):
            raise ValueError("Available integrations must expose a managed execution protocol.")
        if set(item.default_base_urls) - set(item.supported_protocols):
            raise ValueError("Endpoint defaults must belong to implemented protocols.")
    return catalog


def builtin_integrations() -> ProviderIntegrationCatalog:
    """Return owned metadata without loading SDKs, discovering models, or making requests."""
    return _catalog().model_copy(deep=True)


def builtin_integration(integration_id: str) -> ProviderIntegration | None:
    return next(
        (item.model_copy(deep=True) for item in _catalog().items if item.id == integration_id),
        None,
    )


def validate_integration_protocol(
    integration_id: str | None, protocol: str, sdk_runtime_ref: str | None = None
) -> None:
    if (sdk_runtime_ref is not None and integration_id not in SDK_ADAPTERS) or (
        integration_id in SDK_ADAPTERS
        and integration_id not in CORE_SDK_ADAPTERS
        and sdk_runtime_ref is None
    ):
        raise ValueError("A locked SDK runtime is required only for native worker integrations.")
    if (
        protocol
        in {
            "google_genai",
            "ollama_chat",
            "cohere_chat",
            "contextual_generate",
            "runpod_jobs",
            "kinetica_sql",
            "google_vertex",
            "anthropic_vertex",
            "bedrock_converse",
            "watsonx_chat",
            "oci_chat",
            "oci_deployment",
            "apple_foundation",
            "kalibr_router",
            "spendguard",
        }
        and integration_id not in SDK_ADAPTERS
    ):
        raise ValueError("This native protocol requires its installed builtin SDK integration.")
    if integration_id is None:
        return
    integration = builtin_integration(integration_id)
    if integration is None:
        raise ValueError("Unknown builtin provider integration.")
    if integration.implementation_status != "available":
        raise ValueError("The selected builtin integration does not yet have a runtime adapter.")
    if protocol not in integration.supported_protocols:
        raise ValueError("The selected builtin integration does not implement this protocol.")
