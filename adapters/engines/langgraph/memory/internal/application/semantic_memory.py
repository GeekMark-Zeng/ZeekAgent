"""Use a rebuildable native Store index while keeping memory facts authoritative."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from langchain_core.embeddings import Embeddings
from pydantic import ValidationError

from zeekagent.adapters.engines.runtime.execution.api.model_selection import select_provider
from zeekagent.adapters.engines.runtime.execution.api.providers import ProviderService
from zeekagent.adapters.filesystem.api.files import ConfigurationDocument
from zeekagent.adapters.models.api.embeddings import EmbeddingFactory
from zeekagent.adapters.storage.api.semantic_index import SemanticIndexBackend
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.memories import Memory
from zeekagent.domain.models import MemorySettings
from zeekagent.domain.providers import Provider, ProviderFileEntry
from zeekagent.domain.runs import Usage
from zeekagent.domain.serialization import content_digest
from zeekagent.ports.api.provider_identity import provider_id


class QueryCacheEmbeddings(Embeddings):
    """Share a query vector across authorized namespaces within one search only."""

    def __init__(self, model: Embeddings) -> None:
        self.model = model
        self.queries: dict[str, list[float]] = {}

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError("The memory index requires asynchronous embeddings.")

    def embed_query(self, text: str) -> list[float]:
        raise NotImplementedError("The memory index requires asynchronous embeddings.")

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        missing = list(dict.fromkeys(text for text in texts if text not in self.queries))
        if missing:
            vectors = await self.model.aembed_documents(missing)
            self.queries.update(zip(missing, vectors, strict=True))
        return [self.queries[text] for text in texts]

    async def aembed_query(self, text: str) -> list[float]:
        if text not in self.queries:
            self.queries[text] = await self.model.aembed_query(text)
        return self.queries[text]


@dataclass(frozen=True)
class SemanticMatch:
    memory_id: str
    version: int
    digest: str
    score: float


def index_signature(provider: Provider) -> str:
    profile = provider.definition.embedding_profile
    assert profile is not None
    return content_digest(
        {
            "format_revision": 2,
            "provider_id": provider.id,
            "profile": profile.model_dump(mode="json"),
        }
    )


class SemanticMemoryIndex:
    def __init__(
        self,
        providers: ProviderService,
        settings: AppSettings,
        factory: EmbeddingFactory,
        capacity: asyncio.Semaphore,
        *,
        storage: SemanticIndexBackend,
        read_model_documents: Callable[
            [], Awaitable[tuple[ConfigurationDocument, ConfigurationDocument]]
        ],
        read_workspace_settings: Callable[[str], Awaitable[object]] | None = None,
    ) -> None:
        self.providers, self.settings, self.factory, self.capacity = (
            providers,
            settings,
            factory,
            capacity,
        )
        self.lock = asyncio.Lock()
        self.storage = storage
        self._read_model_documents = read_model_documents
        self._read_workspace_settings = read_workspace_settings

    async def refresh_workspaces(self, identifiers: set[str]) -> None:
        for workspace in sorted(identifiers):
            if self._read_workspace_settings is None:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Workspace index settings are unavailable.", 403
                )
            await self._read_workspace_settings(workspace)

    async def _selected_entry(
        self, for_retrieval: bool, *, for_cleanup: bool = False
    ) -> ProviderFileEntry | None:
        user, workspace = await self._read_model_documents()
        raw = user.settings.get("memory", {})
        if not isinstance(raw, dict):
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Memory settings must be an object.", 422)
        try:
            settings = MemorySettings.model_validate({**self.settings.memory.model_dump(), **raw})
        except ValidationError as error:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The memory settings are invalid.", 422
            ) from error
        if (
            settings.embedding_provider_ref is None
            or for_retrieval
            and not settings.retrieval_enabled
        ):
            return None
        try:
            entry, _ = select_provider(user, workspace, None, settings.embedding_provider_ref)
        except ServiceError as error:
            # An explicitly missing or disabled target has no current projection. Configuration
            # read failures above must still abort this pass and preserve valid indexes.
            if for_cleanup and error.code in (
                ErrorCode.RESOURCE_NOT_FOUND,
                ErrorCode.DEPENDENCY_UNAVAILABLE,
            ):
                return None
            raise
        return entry

    async def still_selected_for_retrieval(self, provider: Provider) -> bool:
        entry = await self._selected_entry(True)
        return (
            entry is not None
            and provider_id(entry, None) == provider.id
            and entry.definition.embedding_profile == provider.definition.embedding_profile
        )

    async def selected(
        self, *, for_retrieval: bool = False, for_cleanup: bool = False
    ) -> Provider | None:
        entry = await self._selected_entry(for_retrieval, for_cleanup=for_cleanup)
        if entry is None or for_cleanup and entry.definition.embedding_profile is None:
            return None
        await self.providers.catalog.refresh(None)
        provider = await self.providers.get(provider_id(entry, None))
        if not provider.enabled:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The embedding provider is disabled.", 403
            )
        if provider.definition.embedding_profile is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The selected provider has no embedding profile.",
                503,
            )
        return provider

    async def search(
        self,
        query: str,
        memories: list[Memory],
        provider: Provider,
        candidate_limit: int,
    ) -> tuple[list[SemanticMatch], Usage]:
        try:
            return await self._search(query, memories, provider, candidate_limit)
        except ServiceError:
            raise
        except Exception as error:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The semantic memory index or embedding service is unavailable.",
                503,
            ) from error

    async def _search(
        self,
        query: str,
        memories: list[Memory],
        provider: Provider,
        candidate_limit: int,
    ) -> tuple[list[SemanticMatch], Usage]:
        profile = provider.definition.embedding_profile
        assert profile is not None
        if not memories:
            return [], Usage()
        signature = index_signature(provider)
        namespace_prefix = ("zeek_memory_index", signature)
        groups = sorted({(memory.scope, memory.scope_id) for memory in memories})
        async with self.lock, self.capacity:
            async with self.factory.open(
                provider, timeout_seconds=self.settings.limits.tool_timeout_seconds
            ) as session:
                async with self.storage.open(
                    profile.dimensions, QueryCacheEmbeddings(session.model)
                ) as store:
                    await store.prepare()
                    for memory in memories:
                        namespace = (*namespace_prefix, memory.scope, memory.scope_id)
                        value = {
                            "content": memory.content,
                            "source_id": memory.id,
                            "source_version": memory.version,
                            "source_digest": content_digest(memory.content),
                        }
                        existing = await store.read_source(namespace, memory.id)
                        if (
                            existing is None
                            or any(existing.value.get(key) != item for key, item in value.items())
                            or await store.pending(namespace, memory.id)
                        ):
                            await store.publish_source(namespace, memory.id, value)
                    matches = []
                    for scope, scope_id in groups:
                        found = await store.find_sources(
                            (*namespace_prefix, scope, scope_id), query=query, limit=candidate_limit
                        )
                        for item in found:
                            if item.score is not None:
                                matches.append(
                                    SemanticMatch(
                                        str(item.value["source_id"]),
                                        int(item.value["source_version"]),
                                        str(item.value["source_digest"]),
                                        float(item.score),
                                    )
                                )
                    return sorted(
                        matches, key=lambda item: (-item.score, item.memory_id)
                    ), session.observer.usage

    async def rebuild(
        self,
        memories: list[Memory],
        provider: Provider,
        job_id: str,
        authorize: Callable[[], Awaitable[None]],
    ) -> tuple[Usage, bool]:
        profile = provider.definition.embedding_profile
        assert profile is not None
        async with self.factory.open(
            provider, timeout_seconds=self.settings.limits.tool_timeout_seconds
        ) as session:
            async with self.storage.open(profile.dimensions, session.model) as store:
                async with self.lock:
                    await store.prepare()
                for memory in memories:
                    async with self.lock, self.capacity:
                        await authorize()
                        selected = await self.selected()
                        if selected is None or index_signature(selected) != index_signature(
                            provider
                        ):
                            raise ServiceError(
                                ErrorCode.DEPENDENCY_CONFLICT,
                                "The selected embedding configuration changed during rebuild.",
                                409,
                            )
                        namespace = (
                            "zeek_memory_index",
                            index_signature(provider),
                            memory.scope,
                            memory.scope_id,
                        )
                        value = {
                            "content": memory.content,
                            "source_id": memory.id,
                            "source_version": memory.version,
                            "source_digest": content_digest(memory.content),
                            "rebuild_job_id": job_id,
                        }
                        current = await store.read_source(namespace, memory.id)
                        if (
                            current is None
                            or current.value != value
                            or await store.pending(namespace, memory.id)
                        ):
                            await store.publish_source(namespace, memory.id, value)
                return session.observer.usage, bool(session.observer.observations)
