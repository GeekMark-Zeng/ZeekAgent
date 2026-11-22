"""Recall from the user's coordination index under a live, source-specific indexing grant."""

import asyncio
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from itertools import batched
from time import monotonic

from langchain_core.embeddings import Embeddings

from zeekagent.domain.coordination_memories import CoordinationMemory
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.hyper_context import HyperContextSource, HyperMemoryRetrieval
from zeekagent.domain.providers import Provider
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.contracts.api.coordination import CoordinationRoute, UserInputReference
from zeekagent.modules.contracts.api.coordinator_models import CoordinationIndexRoute
from zeekagent.modules.contracts.api.provider_identity import activation_digest
from zeekagent.modules.memory.internal.application.semantic_memory import (
    SemanticMemoryIndex,
    index_signature,
)
from zeekagent.modules.storage.api.coordination_memories import (
    CoordinationIndexAccess,
    CoordinationMemoryJournal,
    index_source_changed,
)
from zeekagent.modules.storage.api.jobs import JobLease


class PreparedVectors(Embeddings):
    """Native Store publication uses a digest and its precomputed vector, without network I/O."""

    def __init__(self) -> None:
        self.by_digest: dict[str, list[float]] = {}

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.by_digest[text] for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.by_digest[text]


def index_access(
    journal: CoordinationMemoryJournal,
    provider: Provider,
    routes: Sequence[CoordinationRoute],
    index: SemanticMemoryIndex,
) -> CoordinationIndexAccess:
    profile = provider.definition.embedding_profile
    assert profile is not None
    return CoordinationIndexAccess(
        journal.db,
        routes,
        CoordinationIndexRoute.from_profile(provider.id, profile),
        CoordinationRoute(provider.id, activation_digest(provider.definition, None)),
        index.refresh_workspaces,
    )


def matches(fact: CoordinationMemory, source: HyperContextSource) -> bool:
    return (
        fact.status == "active"
        and fact.version == source.version
        and fact.basis.strength != "inferred_experience"
        and fact.basis.input_id == source.input_id
        and fact.basis.input_digest == source.input_digest
        and fact.basis.input_revision == source.input_revision
        and fact.basis.policy_revision == source.policy_revision
        and content_digest(fact.content) == source.digest
    )


@dataclass(frozen=True, slots=True)
class CoordinationIndexQuery:
    index: SemanticMemoryIndex
    lease: JobLease
    inputs: tuple[UserInputReference, ...]
    grant: CoordinationIndexRoute

    async def search(
        self,
        journal: CoordinationMemoryJournal,
        query: str,
        routes: Sequence[CoordinationRoute],
        exclude: Collection[str],
        limit: int,
    ) -> tuple[list[CoordinationMemory], HyperMemoryRetrieval | None]:
        started = monotonic()
        receipt: HyperMemoryRetrieval | None = None
        try:
            # Reserve most of the existing job deadline for planning or report analysis.
            async with asyncio.timeout(self.index.settings.limits.tool_timeout_seconds / 4):
                index = self.index
                provider = await index.selected(for_retrieval=True)
                if provider is None or not provider.definition.embedding_profile:
                    return [], None
                access = index_access(journal, provider, routes, index)
                if self.grant != access.index:
                    return [], None
                owner, sources = await access.sources(exclude=exclude)
                if not owner or not sources:
                    return [], None
                profile = provider.definition.embedding_profile
                signature = index_signature(provider)
                namespace = ("zeek_memory_index", signature, "coordination", owner)
                receipt = HyperMemoryRetrieval(
                    provider_id=provider.id, model=profile.model, status="searched"
                )
                sending: dict[str, HyperContextSource] = {}

                async def authorize() -> None:
                    batch_sources = sending or sources
                    await index.refresh_workspaces(
                        {s.report.workspace_id for s in batch_sources.values() if s.report}
                    )
                    if not await index.still_selected_for_retrieval(provider):
                        raise index_source_changed()
                    # A query needs a live destination; a document batch needs every exact source.
                    await access.require_send(
                        self.lease,
                        self.inputs,
                        query,
                        batch_sources,
                        all_required=bool(sending),
                    )

                revisions = {key: (s.version, s.digest) for key, s in sources.items()}
                prepared = PreparedVectors()
                async with index.storage.open(profile.dimensions, prepared) as store:
                    async with index.lock:
                        await store.prepare()
                        warm = set(
                            await store.eligible_vectors(namespace, revisions, profile.dimensions)
                        )
                    async with index.factory.open(
                        provider,
                        timeout_seconds=index.settings.limits.tool_timeout_seconds,
                        authorize_input=authorize,
                    ) as session:
                        try:
                            for batch in batched((key for key in sources if key not in warm), 32):
                                facts = await journal.facts.coordination_batch(batch)
                                sending = {
                                    key: sources[key]
                                    for key in batch
                                    if key in facts and matches(facts[key], sources[key])
                                }
                                if not sending:
                                    continue
                                texts = list(dict.fromkeys(facts[key].content for key in sending))
                                async with index.capacity:
                                    vectors = await session.model.aembed_documents(texts)
                                prepared.by_digest = {
                                    content_digest(body): v
                                    for body, v in zip(texts, vectors, strict=True)
                                }
                                async with index.lock:
                                    _, live = await access.sources(ids=sending.keys())
                                    values = {
                                        key: {
                                            "content": s.digest,
                                            "source_digest": s.digest,
                                            "source_id": key,
                                            "source_version": s.version,
                                        }
                                        for key, s in sending.items()
                                        if live.get(key) == s
                                    }
                                    await store.publish_batch(namespace, values)
                                    receipt.indexed_items += len(values)
                            sending = {}
                            async with index.capacity:
                                vector = await session.model.aembed_query(query)
                            await authorize()
                        finally:
                            receipt.usage = session.observer.usage
                    _, current_sources = await access.sources(ids=sources.keys())
                    live_revisions = {
                        key: revisions[key]
                        for key, s in current_sources.items()
                        if sources[key] == s
                    }
                    hits = await store.eligible_vectors(
                        namespace,
                        live_revisions,
                        profile.dimensions,
                        query=vector,
                        limit=limit,
                    )
                    facts = await journal.facts.coordination_batch(hits)
                    found = [
                        facts[key]
                        for key in hits
                        if key in facts and matches(facts[key], sources[key])
                    ]
                    receipt.semantic_hits = len(found)
                    return found, receipt
        except Exception as error:
            # The index is optional. Keep the independently authorized keyword result usable.
            if receipt is not None:
                receipt.status = "unavailable"
                cause: BaseException | None = error
                while cause is not None:
                    if (
                        isinstance(cause, ServiceError)
                        and cause.details.get("reason") == "coordination_index_source_changed"
                    ):
                        receipt.status = "source_changed"
                        break
                    cause = cause.__cause__
            return [], receipt
        finally:
            if receipt is not None:
                receipt.elapsed_ms = round((monotonic() - started) * 1000)
