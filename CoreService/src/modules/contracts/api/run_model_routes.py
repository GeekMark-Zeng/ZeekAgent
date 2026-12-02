"""Check the actual provider identity of a receiver and every contributing model."""

from collections.abc import Iterator

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import RunConfiguration
from zeekagent.modules.contracts.api.provider_identity import activation_digest


def require_routes(binding: ModelBinding, allowed: dict[str, str]) -> None:
    scope = binding.workspace_id if binding.provider_scope == "workspace" else None
    if not binding.provider_resource_id or allowed.get(
        binding.provider_resource_id
    ) != activation_digest(binding.provider, scope):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "The source does not authorize this receiver model route.",
            403,
            details={"reason": "required_source_route_denied"},
        )
    for child in binding.dependencies.values():
        require_routes(child, allowed)


def configuration_bindings(configuration: RunConfiguration) -> Iterator[ModelBinding]:
    for binding in (
        configuration.model_binding,
        *configuration.fallback_bindings,
        configuration.intent_binding,
        *configuration.intent_fallback_bindings,
        configuration.summary_binding,
        *configuration.summary_fallback_bindings,
        configuration.extraction_binding,
        *configuration.extraction_fallback_bindings,
    ):
        if binding is not None:
            yield binding


def issued_configuration_routes(configuration: RunConfiguration) -> dict[str, str]:
    routes = {}
    remaining = list(configuration_bindings(configuration))
    while remaining:
        binding = remaining.pop()
        if binding.provider_resource_id:
            scope = binding.workspace_id if binding.provider_scope == "workspace" else None
            routes[binding.provider_resource_id] = activation_digest(binding.provider, scope)
        remaining.extend(binding.dependencies.values())
    return routes


def require_configuration_routes(configuration: RunConfiguration, routes: dict[str, str]) -> None:
    for binding in configuration_bindings(configuration):
        require_routes(binding, routes)


def require_receiver_capabilities(
    configuration: RunConfiguration,
    *,
    tools: bool,
    vision: bool = False,
    image_types: tuple[str, ...] = (),
) -> None:
    for binding in (configuration.model_binding, *configuration.fallback_bindings):
        if binding is None:
            continue
        for name, required, supported in (
            ("tool_calling", tools, binding.profile.tool_calling),
            ("vision", vision or bool(image_types), binding.profile.vision),
        ):
            if required and not supported:
                raise ServiceError(
                    ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                    "The selected receiver lacks a capability required by this work item.",
                    422,
                    details={
                        "reason": f"receiver_{name}_required",
                        "capability": name,
                        "model_ref": binding.model_ref,
                    },
                )
        accepted = binding.profile.image_media_types
        if accepted and (unsupported := set(image_types).difference(accepted)):
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "The selected receiver cannot accept a required source image format.",
                422,
                details={
                    "reason": "receiver_image_format_unsupported",
                    "capability": "vision",
                    "model_ref": binding.model_ref,
                    "media_types": [*sorted(unsupported)],
                },
            )
