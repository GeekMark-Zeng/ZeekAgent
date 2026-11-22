"""Native OpenAI-compatible embeddings with scoped clients and observed response validation."""

from __future__ import annotations

import math
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import httpx2

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import Provider, ProviderDefinition
from zeekagent.domain.runs import Usage
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)
from zeekagent.modules.contracts.api.credentials import CredentialReader, CredentialReadView
from zeekagent.modules.contracts.api.threads import joined_thread

if TYPE_CHECKING:
    from langchain_openai import OpenAIEmbeddings


def token_count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


class EmbeddingObserver:
    def __init__(self, client: Any, dimensions: int) -> None:
        self.client = client
        self.dimensions = dimensions
        self.observations: list[Usage] = []

    @property
    def usage(self) -> Usage:
        if not self.observations:
            return Usage()
        counts = {}
        for name in ("input_tokens", "total_tokens"):
            values = [getattr(item, name) for item in self.observations]
            counts[name] = sum(values) if all(value is not None for value in values) else None
        return Usage.model_validate({**counts, "output_tokens": 0, "source": "provider"})

    async def create(self, **kwargs: Any) -> Any:
        raw = await self.client.with_raw_response.create(**kwargs)
        response = raw.http_response.json()
        if not isinstance(response, dict):
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The embedding response is invalid.", 503
            )
        usage = response.get("usage")
        usage = usage if isinstance(usage, dict) else {}
        self.observations.append(
            Usage(
                input_tokens=token_count(usage.get("prompt_tokens")),
                total_tokens=token_count(usage.get("total_tokens")),
                output_tokens=0,
                source="provider",
            )
        )
        data = response.get("data")
        inputs = kwargs.get("input")
        expected = len(inputs) if isinstance(inputs, list) else 1
        if not isinstance(data, list) or len(data) != expected:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The embedding response count is invalid.", 503
            )
        for position, item in enumerate(data):
            vector = item.get("embedding") if isinstance(item, dict) else None
            if (
                not isinstance(item, dict)
                or type(item.get("index")) is not int
                or item.get("index") != position
                or not isinstance(vector, list)
                or len(vector) != self.dimensions
                or any(
                    not isinstance(value, (int, float))
                    or isinstance(value, bool)
                    or not math.isfinite(value)
                    for value in vector
                )
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "The embedding response has invalid indices, dimensions, or coordinates.",
                    503,
                )
        return raw.parse()


@dataclass(frozen=True)
class EmbeddingSession:
    model: OpenAIEmbeddings
    observer: EmbeddingObserver


class EmbeddingFactory:
    def __init__(
        self,
        credentials: CredentialReader,
        authorize: Callable[[Provider], Awaitable[None]],
        *,
        max_response_bytes: int,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.credentials = CredentialReadView(credentials.resolve)
        self.authorize = authorize
        self.max_response_bytes = max_response_bytes
        self.transport = transport

    @asynccontextmanager
    async def open(
        self,
        provider: Provider,
        *,
        timeout_seconds: float = 120,
        authorize_input: Callable[[], Awaitable[None]] | None = None,
    ) -> AsyncIterator[EmbeddingSession]:
        profile = provider.definition.embedding_profile
        if profile is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "Configure an embedding profile first.", 503
            )
        target = ProviderDefinition(
            name=provider.definition.name,
            protocol="openai_chat",
            base_url=profile.base_url,
            credential_ref=profile.credential_ref,
            model_profiles=[],
        )

        async def authorize() -> None:
            await self.authorize(provider)

        async with provider_clients(
            target,
            provider.source.scope_id,
            self.credentials,
            authorize,
            transport=self.transport,
            timeout_seconds=timeout_seconds,
            max_response_bytes=self.max_response_bytes,
            embedding=True,
            before_send=authorize_input,
        ) as clients:
            observer = EmbeddingObserver(clients.async_.embeddings, profile.dimensions)
            options: dict[str, Any] = {
                "model": profile.model,
                "dimensions": profile.request_dimensions,
                "base_url": profile.base_url,
                "api_key": "zeek-managed-credential",
                "organization": "",
                "openai_proxy": "",
                "max_retries": 0,
                "check_embedding_ctx_length": False,
                "chunk_size": 32,
                "model_kwargs": {"encoding_format": "float"},
                "client": clients.sync.embeddings,
                "async_client": observer,
                "request_timeout": timeout_seconds,
            }

            def build_model() -> OpenAIEmbeddings:
                from langchain_openai import OpenAIEmbeddings

                return OpenAIEmbeddings(**options)

            yield EmbeddingSession(await joined_thread(build_model), observer)
