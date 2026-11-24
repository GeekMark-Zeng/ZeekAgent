"""Credential-free facts frozen at coordination admission."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import Field, JsonValue

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.hyper_handoffs import HyperFileHandoffState
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.providers import EmbeddingProfile, ModelBinding
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.contracts.api.provider_identity import activation_digest


class CoordinationIndexRoute(StrictModel):
    """An explicit indexing destination, separate from permission to send a chat prompt."""

    provider_id: str
    endpoint_ref: str

    @classmethod
    def from_profile(cls, identity: str, profile: EmbeddingProfile) -> "CoordinationIndexRoute":
        return cls(
            provider_id=identity,
            endpoint_ref=content_digest(
                {
                    "purpose": "coordination_memory_index",
                    "base_url": profile.base_url,
                    "credential_ref": profile.credential_ref,
                }
            ),
        )


@dataclass(frozen=True, slots=True)
class ModelLookup:
    resolve: Callable[[str | None], ModelBinding]
    index_route: CoordinationIndexRoute | None = None

    def __call__(self, reference: str | None) -> ModelBinding:
        return self.resolve(reference)

    def receiver_reference(self, name: str, routes: dict[str, str]) -> str:
        """Pin a short name only when the user's authorized catalog identifies one provider."""
        candidates = []
        for provider, digest in routes.items():
            try:
                binding = self.resolve(f"{provider}/{name}")
            except ServiceError:
                continue
            if (
                binding.provider_resource_id == provider
                and activation_digest(binding.provider, None) == digest
            ):
                candidates.append(binding.model_ref)
        return candidates[0] if len(candidates) == 1 else name


LoadUserModels = Callable[[], Awaitable[ModelLookup]]


class FrozenModelRoute(StrictModel):
    model_ref: str
    provider_id: str
    provider_name: str | None = None
    model_name: str
    binding_digest: str
    routes: dict[str, str]


class FrozenCoordinationModel(FrozenModelRoute):
    config_revision: PositiveInt
    source: Literal["explicit", "user_default"]
    index_route: CoordinationIndexRoute | None = Field(default=None, exclude_if=lambda v: v is None)
    fallbacks: tuple[FrozenModelRoute, ...] = Field(default=(), exclude_if=lambda v: not v)

    @property
    def coordination_routes(self) -> dict[str, str]:
        """Global input grants do not change the routes issued to workspace execution."""
        if not self.fallbacks:
            return self.routes
        return {k: v for route in (self, *self.fallbacks) for k, v in route.routes.items()}


def freeze_route(binding: ModelBinding) -> FrozenModelRoute:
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
    return FrozenModelRoute(
        model_ref=binding.model_ref,
        provider_id=binding.provider_resource_id,
        provider_name=binding.provider.name,
        model_name=binding.profile.name,
        binding_digest=content_digest(profiles),
        routes=routes,
    )


def freeze_model(
    binding: ModelBinding,
    revision: int,
    source: Literal["explicit", "user_default"],
    lookup: ModelLookup | None = None,
) -> FrozenCoordinationModel:
    primary = freeze_route(binding)
    alternatives: list[FrozenModelRoute] = []
    seen = {(primary.provider_id, primary.model_name)}
    for name in binding.provider.fallback_model_refs if lookup else ():
        assert lookup is not None
        try:
            candidate = lookup(name)
        except ServiceError:
            # An unavailable optional destination acquires no grant at intake.
            continue
        identity = (candidate.provider_resource_id or "", candidate.profile.name)
        if identity not in seen:
            alternatives.append(freeze_route(candidate))
            seen.add(identity)
    return FrozenCoordinationModel(
        **primary.model_dump(),
        config_revision=revision,
        source=source,
        fallbacks=tuple(alternatives),
    )


@dataclass(frozen=True, slots=True)
class PlanningInput:
    input_id: str
    revision: int
    text: str
    permitted_model: FrozenCoordinationModel | None
    designations: str = ""
    file_rules: tuple[HyperFileHandoffState, ...] = ()
    project_instruction: str | None = None

    @property
    def work(self) -> str:
        return self.text if self.project_instruction is None else self.project_instruction
