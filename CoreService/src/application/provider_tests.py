"""Accept explicit provider probes and execute them through the managed native adapter."""

import asyncio
from collections.abc import Callable

from langchain_core.messages import AIMessage, HumanMessage

from zeekagent.application.embedding_tests import EmbeddingTests
from zeekagent.application.jobs import JobLease, JobService
from zeekagent.application.providers import ProviderService
from zeekagent.config import AppSettings
from zeekagent.configuration.model_selection import ModelResolver
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import ProviderTestJobResult
from zeekagent.domain.models import Diagnostic, PositiveInt, StrictModel
from zeekagent.domain.providers import ModelBinding, ProviderTest
from zeekagent.integrations.models import ModelAuthorizer, ModelFactory
from zeekagent.integrations.provider_failures import provider_failure_diagnostic
from zeekagent.persistence.transactions import MutationResult
from zeekagent.runtime.model_observer import reported_usage
from zeekagent.runtime.policy import ModelTargetPolicy


class ProviderProbePayload(StrictModel):
    provider_id: str
    binding: ModelBinding
    timeout_seconds: PositiveInt


class ProviderTests:
    def __init__(
        self,
        providers: ProviderService,
        jobs: JobService,
        settings: AppSettings,
        factory_builder: Callable[[ModelAuthorizer], ModelFactory],
        capacity: asyncio.Semaphore,
        embedding_tests: EmbeddingTests | None = None,
    ) -> None:
        self.providers = providers
        self.jobs = jobs
        self.settings = settings
        self.factory_builder = factory_builder
        self.capacity = capacity
        self.embedding_tests = embedding_tests
        self.resolver = ModelResolver(jobs.database, settings)
        self.policy = ModelTargetPolicy(jobs.database, settings)

    async def accept(self, provider_id: str, request: ProviderTest, key: str) -> MutationResult:
        path = f"/api/v1/providers/{provider_id}/tests"
        semantics = request.model_dump(mode="json")
        replay = await self.jobs.database.replay("POST", path, key, semantics)
        if replay is not None:
            return replay
        provider = await self.providers.get(provider_id)
        if not provider.enabled:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Enable this provider before testing its endpoint.",
                403,
            )
        if request.test_kind == "embedding":
            if self.embedding_tests is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "Embedding probes are not configured.", 503
                )
            return await self.embedding_tests.accept(
                provider, key, self.settings.limits.tool_timeout_seconds
            )
        reference = request.model_ref
        if reference is None:
            if len(provider.definition.model_profiles) != 1:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "Select a model explicitly when the provider has zero or multiple profiles.",
                    422,
                )
            reference = provider.id + "/" + provider.definition.model_profiles[0].name
        selected = await self.resolver.resolve(
            workspace_id=provider.source.scope_id,
            turn_model=reference,
            turn_model_present=True,
            session_model=None,
        )
        if selected.provider_resource_id != provider.id:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "The selected model belongs to a different provider.",
                422,
            )
        payload = ProviderProbePayload(
            provider_id=provider.id,
            binding=selected,
            timeout_seconds=self.settings.limits.tool_timeout_seconds,
        )
        return await self.jobs.enqueue(
            "provider_test",
            path,
            key,
            semantics,
            payload.model_dump(mode="json"),
            recovery_policy="reconcile",
        )

    async def execute(self, lease: JobLease) -> ProviderTestJobResult:
        if lease.payload.get("test_kind") == "embedding":
            if self.embedding_tests is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "Embedding probes are not configured.", 503
                )
            return await self.embedding_tests.execute(lease)
        payload = ProviderProbePayload.model_validate(lease.payload)
        binding = payload.binding.model_copy(
            update={
                "profile": payload.binding.profile.model_copy(
                    update={"max_output_tokens": min(32, payload.binding.profile.max_output_tokens)}
                )
            }
        )
        try:
            async with self.capacity:
                async with self.factory_builder(self.policy.authorize).open(
                    binding, timeout_seconds=payload.timeout_seconds
                ) as model:
                    response = await model.ainvoke([HumanMessage(content="Reply with OK.")])
            if not isinstance(response, AIMessage):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "The provider returned no assistant message.",
                    503,
                )
            return ProviderTestJobResult(
                provider_id=payload.provider_id,
                test_kind="chat",
                valid=True,
                usage=reported_usage(response),
            )
        except Exception as error:
            diagnostic = provider_failure_diagnostic(error) or Diagnostic(
                code=error.code.value
                if isinstance(error, ServiceError)
                else "provider_test_failed",
                message=error.message
                if isinstance(error, ServiceError)
                else "The provider did not complete the configured probe.",
                severity="error",
            )
            return ProviderTestJobResult(
                provider_id=payload.provider_id,
                test_kind="chat",
                valid=False,
                diagnostics=[diagnostic],
            )
