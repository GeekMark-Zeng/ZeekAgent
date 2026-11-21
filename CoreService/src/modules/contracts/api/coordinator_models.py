"""Credential-free facts frozen at coordination admission."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import JsonValue

from zeekagent.domain.hyper_handoffs import HyperFileHandoffState
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.contracts.api.provider_identity import activation_digest

ModelLookup = Callable[[str | None], ModelBinding]
LoadUserModels = Callable[[], Awaitable[ModelLookup]]


class FrozenCoordinationModel(StrictModel):
    model_ref: str
    provider_id: str
    provider_name: str | None = None
    model_name: str
    config_revision: PositiveInt
    source: Literal["explicit", "user_default"]
    binding_digest: str
    routes: dict[str, str]


def freeze_model(
    binding: ModelBinding, revision: int, source: Literal["explicit", "user_default"]
) -> FrozenCoordinationModel:
    routes = {}
    profiles: list[JsonValue] = []
    for label, item in [(None, binding), *sorted(binding.dependencies.items())]:
        if not item.provider_resource_id or item.provider_scope != "user" or item.workspace_id:
            raise ValueError("Coordination requires an identified user-scoped model route.")
        endpoint = activation_digest(item.provider, None)
        routes[item.provider_resource_id] = endpoint
        profiles.append(
            [
                label,
                item.provider_resource_id,
                endpoint,
                item.profile.model_dump(mode="json"),
            ]
        )
    assert binding.provider_resource_id is not None
    return FrozenCoordinationModel(
        model_ref=binding.model_ref,
        provider_id=binding.provider_resource_id,
        provider_name=binding.provider.name,
        model_name=binding.profile.name,
        config_revision=revision,
        source=source,
        binding_digest=content_digest(profiles),
        routes=routes,
    )


@dataclass(frozen=True, slots=True)
class PlanningInput:
    input_id: str
    revision: int
    text: str
    permitted_model: FrozenCoordinationModel | None
    designations: str = ""
    file_rules: tuple[HyperFileHandoffState, ...] = ()
