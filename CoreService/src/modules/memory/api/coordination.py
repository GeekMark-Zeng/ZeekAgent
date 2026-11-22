"""Retrieve user-approved coordination preferences without a project Run or project memory view."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_context import HyperContextSource
from zeekagent.domain.models import MemorySettings
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.contracts.api.coordination import CoordinationRoute
from zeekagent.modules.storage.api.coordination_memories import CoordinationMemoryJournal


@dataclass(frozen=True, slots=True)
class RecalledPreferences:
    fragments: list[str]
    sources: tuple[HyperContextSource, ...]
    experiences: list[str] = field(default_factory=list)


async def recall_preferences(
    journal: CoordinationMemoryJournal,
    query: str,
    routes: tuple[CoordinationRoute, ...],
    settings: Callable[[], Awaitable[MemorySettings]],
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
        return RecalledPreferences([], ())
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
            )
        )
    return RecalledPreferences(fragments, tuple(sources), experiences)
