"""Resolve user-level model bindings outside business write transactions."""

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.providers import ModelBinding
from zeekagent.modules.contracts.api.coordinator_models import ModelLookup
from zeekagent.modules.execution.internal.configuration.model_selection import ModelResolver


class UserCoordinatorModels:
    def __init__(self, resolver: ModelResolver) -> None:
        self.resolver = resolver

    async def load(self) -> ModelLookup:
        try:
            user, empty = await self.resolver.documents(None)
        except ServiceError as error:

            def unavailable(reference: str | None, failure: ServiceError = error) -> ModelBinding:
                raise failure

            return unavailable

        def resolve(reference: str | None) -> ModelBinding:
            return self.resolver.resolve_documents(
                user,
                empty,
                workspace_id=None,
                turn_model=reference,
                turn_model_present=reference is not None,
                session_model=None,
            )

        return resolve
