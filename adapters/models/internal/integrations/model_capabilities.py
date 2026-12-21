"""Conservative request policies for every builtin integration and custom endpoints."""

from dataclasses import dataclass
from typing import Any

from zeekagent.domain.provider_integrations import builtin_integrations
from zeekagent.domain.providers import ModelBinding

# Unknown capabilities use locally validated text rather than speculative API parameters.
JSON_MODE_INTEGRATIONS = frozenset(
    {
        "chatopenai",
        "azurechatopenai",
        "chatdeepseek",
        "chatgroq",
        "chatmistralai",
        "chatfireworks",
        "chattogether",
        "chatxai",
    }
)
NATIVE_SCHEMA_INTEGRATIONS = frozenset(
    {
        "chatopenai",
        "azurechatopenai",
        "chatanthropic",
        "chatanthropictools",
        "chatgooglegenerativeai",
        "chatvertexai",
        "chatanthropicvertex",
        "chatollama",
        "chatgroq",
        "chatxai",
        "chatfireworks",
        "chattogether",
        "chatcohere",
    }
)
FORCED_TOOL_INTEGRATIONS = frozenset({"chatopenai", "azurechatopenai"})


@dataclass(frozen=True)
class ProviderCapabilities:
    integration_id: str | None
    protocol: str
    json_mode: bool = False
    native_schema: bool = False
    forced_tools: bool = False

    def model_metadata(self, declared: dict[str, Any]) -> dict[str, Any]:
        return {
            "zeek_capabilities": {
                "json_mode": self.json_mode,
                "native_schema": self.native_schema and declared.get("structured_output") is True,
                "forced_tools": self.forced_tools,
                "requires_object_variants": self.protocol
                in {"anthropic_messages", "anthropic_vertex"},
            }
        }


def capability_catalog() -> dict[str, tuple[ProviderCapabilities, ...]]:
    return {
        item.id: tuple(
            provider_capabilities(item.id, protocol) for protocol in item.supported_protocols
        )
        for item in builtin_integrations().items
    }


def provider_capabilities(integration_id: str | None, protocol: str) -> ProviderCapabilities:
    return ProviderCapabilities(
        integration_id=integration_id,
        protocol=protocol,
        json_mode=protocol == "openai_chat" and integration_id in JSON_MODE_INTEGRATIONS,
        native_schema=(
            integration_id in NATIVE_SCHEMA_INTEGRATIONS
            or integration_id is None
            and protocol in {"openai_chat", "openai_responses", "anthropic_messages"}
            or protocol == "openai_responses"
            and integration_id in {"chatopenai", "chatperplexity"}
        ),
        forced_tools=integration_id in FORCED_TOOL_INTEGRATIONS,
    )


def managed_model_metadata(binding: ModelBinding, declared: dict[str, Any]) -> dict[str, Any]:
    return provider_capabilities(
        binding.provider.integration_id, binding.provider.protocol
    ).model_metadata(declared)
