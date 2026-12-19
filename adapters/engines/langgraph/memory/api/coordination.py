"""Retrieve user-approved coordination preferences without a project Run or project memory view."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from zeekagent.adapters.engines.langgraph.memory.internal.application.coordination_semantic import (
    CoordinationIndexQuery as CoordinationIndexQuery,
)
from zeekagent.adapters.storage.api.coordination_memories import CoordinationMemoryJournal
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_context import HyperContextSource, HyperMemoryRetrieval
from zeekagent.domain.models import MemorySettings
from zeekagent.domain.serialization import content_digest
from zeekagent.ports.api.coordination import CoordinationRoute


@dataclass(frozen=True, slots=True)
class RecalledPreferences:
    fragments: list[str]
    sources: tuple[HyperContextSource, ...]
    experiences: list[str] = field(default_factory=list)
    retrieval: HyperMemoryRetrieval | None = None
    semantic_workspaces: set[str] = field(default_factory=set)


async def recall_preferences(
    journal: CoordinationMemoryJournal,
    query: str,
    routes: tuple[CoordinationRoute, ...],
    settings: Callable[[], Awaitable[MemorySettings]],
    semantic: CoordinationIndexQuery | None = None,
) -> RecalledPreferences:
    if not await journal.has_preferences():
        return RecalledPreferences([], ())
    preferences = await settings()
    if not preferences.retrieval_enabled:
        return RecalledPreferences([], ())
    try:
        rows = await journal.recall(query, routes, preferences.top_k)
    except ServiceError as error:
        if error.code != ErrorCode.DEPENDENCY_UNAVAILABLE:
            raise
        rows = []
    keyword_ids = {row.id for row in rows}
    retrieval = None
    if (
        semantic
        and preferences.embedding_provider_ref
        and query.strip()
        and len(rows) < preferences.top_k
    ):
        extra, retrieval = await semantic.search(
            journal, query, routes, keyword_ids, preferences.top_k - len(rows)
        )
        rows.extend(extra)
    fragments: list[str] = []
    experiences: list[str] = []
    sources = []
    for row in rows:
        policy_revision = row.basis.policy_revision
        if policy_revision is None:
            continue
        if row.basis.report is None:
            fragments.append(row.content)
        else:
            experiences.append(row.content)
        sources.append(
            HyperContextSource(
                kind="memory",
                resource_id=row.id,
                version=row.version,
                digest=content_digest(row.content),
                policy_revision=policy_revision,
                included=True,
                input_id=row.basis.input_id,
                input_revision=row.basis.input_revision,
                input_digest=row.basis.input_digest,
                retrieval_method="keyword" if row.id in keyword_ids else "semantic",
            )
        )
    workspaces = {
        row.basis.report.workspace_id
        for row in rows
        if row.id not in keyword_ids and row.basis.report
    }
    return RecalledPreferences(fragments, tuple(sources), experiences, retrieval, workspaces)
