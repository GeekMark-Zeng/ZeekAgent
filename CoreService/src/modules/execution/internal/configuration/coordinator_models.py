"""Resolve user-level model bindings outside business write transactions."""

from pydantic import ValidationError

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.models import MemorySettings
from zeekagent.domain.providers import ModelBinding
from zeekagent.modules.capabilities.files.api.files import ConfigurationDocument
from zeekagent.modules.contracts.api.coordinator_models import CoordinationIndexRoute, ModelLookup
from zeekagent.modules.contracts.api.provider_identity import provider_id
from zeekagent.modules.execution.internal.configuration.model_selection import (
    ModelResolver,
    select_provider,
)


def selected_index_route(
    user: ConfigurationDocument, memory: MemorySettings
) -> CoordinationIndexRoute | None:
    if not memory.retrieval_enabled or not memory.embedding_provider_ref:
        return None
    try:
        entry, _ = select_provider(
            user, ConfigurationDocument(), None, memory.embedding_provider_ref
        )
    except ServiceError:
        return None
    profile = entry.definition.embedding_profile
    return (
        CoordinationIndexRoute.from_profile(provider_id(entry, None), profile) if profile else None
    )


class UserCoordinatorModels:
    def __init__(self, resolver: ModelResolver) -> None:
        self.resolver = resolver

    async def load(self) -> ModelLookup:
        try:
            user, empty = await self.resolver.documents(None)
        except ServiceError as error:

            def unavailable(reference: str | None, failure: ServiceError = error) -> ModelBinding:
                raise failure

            return ModelLookup(unavailable)

        def resolve(reference: str | None) -> ModelBinding:
            return self.resolver.resolve_documents(
                user,
                empty,
                workspace_id=None,
                turn_model=reference,
                turn_model_present=reference is not None,
                session_model=None,
            )

        grant = None
        raw = user.settings.get("memory", {})
        if isinstance(raw, dict):
            try:
                memory = MemorySettings.model_validate(
                    {**self.resolver.settings.memory.model_dump(), **raw}
                )
                grant = selected_index_route(user, memory)
            except ValidationError:
                # An unavailable optional index must not prevent a valid coordinator binding.
                pass
        return ModelLookup(resolve, grant)
