"""Check the actual provider identity of a receiver and every contributing model."""

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ModelBinding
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
