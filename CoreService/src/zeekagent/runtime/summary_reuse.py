"""Reuse validated summary bytes before loading a large raw conversation projection."""

from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_summaries import load_summary, summary_candidates
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import Run, RunConfiguration


@dataclass(frozen=True)
class SummarySourceMetadata:
    version: int
    digest: str
    pinned: bool
    ordinal: int


@dataclass
class SummarySelection:
    messages: list[HumanMessage] = field(default_factory=list)
    sources: list[ContextSource] = field(default_factory=list)
    covered: set[str] = field(default_factory=set)
    diagnostics: list[Diagnostic] = field(default_factory=list)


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
    for candidate in candidates:
        identities = {source.id for source in candidate.sources}
        if not identities or identities & result.covered:
            continue
        if identities != set(
            ordered_ids[len(result.covered) : len(result.covered) + len(identities)]
        ):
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
        if any(metadata[identifier].pinned for identifier in identities):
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
    for _, message, candidate in sorted(selected, key=lambda item: item[0]):
        result.messages.append(message)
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
