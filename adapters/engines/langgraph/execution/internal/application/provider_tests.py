"""Accept explicit provider probes and execute them through the managed native adapter."""

import asyncio
from collections.abc import Callable

from zeekagent.adapters.engines.langgraph.execution.internal.application.embedding_tests import (
    EmbeddingTests,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.policy import ModelTargetPolicy
from zeekagent.adapters.engines.runtime.execution.internal.application.providers import (
    ProviderService,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.model_selection import (
    ModelResolver,
)
from zeekagent.adapters.models.api.models import ModelAuthorizer, ModelFactory
from zeekagent.adapters.models.api.provider_failures import provider_failure_diagnostic
from zeekagent.adapters.storage.api.jobs import JobLease, JobService
from zeekagent.adapters.storage.api.transactions import MutationResult
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import ProviderTestJobResult
from zeekagent.domain.models import Diagnostic, PositiveInt, StrictModel
from zeekagent.domain.providers import ModelBinding, ProviderTest

from .provider_capability_probe import (
    probe_capabilities,
)

PROVIDER_TEST_TIMEOUT_SECONDS = 20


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
        self.timeout_seconds = min(
            PROVIDER_TEST_TIMEOUT_SECONDS, settings.limits.tool_timeout_seconds
        )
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
            return await self.embedding_tests.accept(provider, key, self.timeout_seconds)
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
            timeout_seconds=self.timeout_seconds,
        )
        return await self.jobs.enqueue(
            "provider_test",
            path,
            key,
            semantics,
            payload.model_dump(mode="json"),
            recovery_policy="reconcile",
        )

    @staticmethod
    def timeout_result(lease: JobLease, seconds: float) -> ProviderTestJobResult:
        return ProviderTestJobResult(
            provider_id=str(lease.payload["provider_id"]),
            test_kind="embedding" if lease.payload.get("test_kind") == "embedding" else "chat",
            valid=False,
            diagnostics=[
                Diagnostic(
                    code="provider_test_timeout",
                    severity="error",
                    message="The model availability test timed out.",
                    details={"timeout_seconds": seconds},
                )
            ],
        )

    async def execute(self, lease: JobLease) -> ProviderTestJobResult:
        if lease.payload.get("test_kind") == "embedding":
            if self.embedding_tests is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "Embedding probes are not configured.", 503
                )
            return await self.embedding_tests.execute(lease)
        payload = ProviderProbePayload.model_validate(lease.payload)
        binding = payload.binding
        try:
            async with self.capacity:
                async with self.factory_builder(self.policy.authorize).open(
                    binding, timeout_seconds=payload.timeout_seconds
                ) as model:
                    result = await probe_capabilities(model)
            return ProviderTestJobResult(
                provider_id=payload.provider_id,
                test_kind="chat",
                valid=True,
                usage=result.usage,
                diagnostics=result.diagnostics,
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
