"""Durable explicit embedding probes use the provider's independent embedding profile."""

import asyncio

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import ProviderTestJobResult
from zeekagent.domain.models import Diagnostic, PositiveInt, StrictModel
from zeekagent.domain.providers import Provider
from zeekagent.domain.runs import Usage
from zeekagent.modules.capabilities.models.api.embeddings import EmbeddingFactory, EmbeddingSession
from zeekagent.modules.storage.api.jobs import JobLease, JobService
from zeekagent.modules.storage.api.transactions import MutationResult


class EmbeddingProbePayload(StrictModel):
    provider_id: str
    provider: Provider
    test_kind: str = "embedding"
    timeout_seconds: PositiveInt


class EmbeddingTests:
    def __init__(
        self, jobs: JobService, factory: EmbeddingFactory, capacity: asyncio.Semaphore
    ) -> None:
        self.jobs = jobs
        self.factory = factory
        self.capacity = capacity

    async def accept(self, provider: Provider, key: str, timeout_seconds: int) -> MutationResult:
        if provider.definition.embedding_profile is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "Configure an embedding profile first.", 503
            )
        payload = EmbeddingProbePayload(
            provider_id=provider.id, provider=provider, timeout_seconds=timeout_seconds
        )
        return await self.jobs.enqueue(
            "provider_test",
            f"/api/v1/providers/{provider.id}/tests",
            key,
            {"test_kind": "embedding"},
            payload.model_dump(mode="json"),
            recovery_policy="reconcile",
        )

    async def execute(self, lease: JobLease) -> ProviderTestJobResult:
        payload = EmbeddingProbePayload.model_validate(lease.payload)
        session: EmbeddingSession | None = None
        try:
            async with self.capacity:
                async with self.factory.open(
                    payload.provider, timeout_seconds=payload.timeout_seconds
                ) as session:
                    await session.model.aembed_query("ZeekAgent connection test.")
            return ProviderTestJobResult(
                provider_id=payload.provider_id,
                test_kind="embedding",
                valid=True,
                usage=session.observer.usage,
            )
        except Exception as error:
            return ProviderTestJobResult(
                provider_id=payload.provider_id,
                test_kind="embedding",
                valid=False,
                usage=session.observer.usage if session is not None else Usage(),
                diagnostics=[
                    Diagnostic(
                        code=error.code.value
                        if isinstance(error, ServiceError)
                        else "provider_test_failed",
                        message=error.message
                        if isinstance(error, ServiceError)
                        else "The provider did not complete the configured embedding probe.",
                        severity="error",
                    )
                ],
            )
