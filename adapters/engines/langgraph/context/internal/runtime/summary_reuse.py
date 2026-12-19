"""Reuse validated summary bytes before loading a large raw conversation projection."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import cast

from langchain_core.messages import AnyMessage, BaseMessage, HumanMessage

from zeekagent.adapters.engines.langgraph.context.internal.application.context_summaries import (
    load_summary,
)
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.context_summaries import summary_candidates
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import Run, RunConfiguration


@dataclass(frozen=True)
class SummarySourceMetadata:
    version: int
    digest: str
    ordinal: int


@dataclass
class SummarySelection:
    messages: list[HumanMessage] = field(default_factory=list)
    sources: list[ContextSource] = field(default_factory=list)
    covered: set[str] = field(default_factory=set)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    positions: dict[str, int] = field(default_factory=dict)

    def weave(
        self,
        messages: Sequence[BaseMessage],
        metadata: Mapping[str, SummarySourceMetadata],
        aliases: Mapping[str, str],
    ) -> list[BaseMessage]:
        """Insert summaries at their original positions without splitting tool exchanges."""
        from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_groups import (
            native_groups,
        )

        pending = sorted(self.messages, key=lambda message: self.positions[message.id or ""])
        result: list[BaseMessage] = []
        for group in native_groups(cast(list[AnyMessage], list(messages))):
            positions = [
                metadata[identifier].ordinal
                for message in group
                if (identifier := aliases.get(message.id or "", message.id or "")) in metadata
            ]
            position = min(positions) if positions else float("inf")
            while pending and self.positions[pending[0].id or ""] < position:
                result.append(pending.pop(0))
            result.extend(group)
        return [*result, *pending]


async def reuse_summaries(
    artifacts: ArtifactService,
    run: Run,
    configuration: RunConfiguration,
    metadata: dict[str, SummarySourceMetadata],
) -> SummarySelection:
    result = SummarySelection()
    try:
        candidates = await summary_candidates(artifacts.database, run, configuration)
    except Exception:
        result.diagnostics.append(
            Diagnostic(
                code="summary_index_unavailable",
                severity="warning",
                message="The summary index is unavailable; original history will be used.",
            )
        )
        return result
    selected = []
    ordered_ids = [
        identifier
        for identifier, item in sorted(metadata.items(), key=lambda pair: pair[1].ordinal)
    ]
    ordinal_by_id = {identifier: index for index, identifier in enumerate(ordered_ids)}
    for candidate in candidates:
        identities = {source.id for source in candidate.sources}
        if not identities or identities & result.covered:
            continue
        positions = [
            ordinal_by_id[identifier] for identifier in identities if identifier in ordinal_by_id
        ]
        if not positions or identities != set(ordered_ids[min(positions) : max(positions) + 1]):
            continue
        if (
            candidate.session_id != run.session_id
            or candidate.context_epoch != configuration.context_epoch
        ):
            continue
        if any(
            source.id not in metadata
            or (metadata[source.id].version, metadata[source.id].digest)
            != (source.version, source.digest)
            for source in candidate.sources
        ):
            continue
        try:
            native = await load_summary(artifacts, candidate)
        except Exception:
            result.diagnostics.append(
                Diagnostic(
                    code="summary_artifact_unavailable",
                    severity="warning",
                    message="A cached summary failed verification; original history will be used.",
                    details={"artifact_id": candidate.artifact_id},
                )
            )
            continue
        result.covered.update(identities)
        selected.append(
            (min(metadata[identifier].ordinal for identifier in identities), native, candidate)
        )
    for position, message, candidate in sorted(selected, key=lambda item: item[0]):
        result.messages.append(message)
        result.positions[message.id or ""] = position
        result.sources.extend(candidate.sources)
    if selected:
        result.diagnostics.append(
            Diagnostic(
                code="context_summary_reused",
                severity="info",
                message="Verified summaries replace unchanged source messages in this input only.",
                details={"artifact_ids": [candidate.artifact_id for _, _, candidate in selected]},
            )
        )
    return result
