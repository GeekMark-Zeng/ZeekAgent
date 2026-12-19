"""Adopt an explicitly applied manual summary at a compatible conversation model boundary."""

from collections.abc import Mapping

from langchain_core.messages import AnyMessage

from zeekagent.adapters.engines.langgraph.context.internal.application.context_summaries import (
    load_summary,
)
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.context_records import ContextRecord
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, RunConfiguration


def supports_live_compression(configuration: RunConfiguration) -> bool:
    return (
        (configuration.workflow is None)
        and configuration.replay_preview_id is None
        and configuration.parent_agent_binding is None
    )


async def adopt_manual_summary(
    artifacts: ArtifactService,
    run: Run,
    configuration: RunConfiguration,
    observer: ModelObserver,
    records: Mapping[str, Message | ContextRecord],
    messages: list[AnyMessage],
) -> list[AnyMessage]:
    if not supports_live_compression(configuration):
        return messages
    observer.context_diagnostics = [
        item
        for item in observer.context_diagnostics
        if item.code
        not in {
            "context_manual_summary_applied",
            "context_manual_summary_not_applicable",
            "manual_summary_unavailable",
        }
    ]
    record = await artifacts.history.active_manual_summary(
        run.session_id, configuration.context_epoch
    )
    if record is None:
        return messages
    if any(
        item.additional_kwargs.get("zeek_summary_artifact") == record.artifact_id
        for item in messages
    ):
        return messages
    expected = {source.id: source for source in record.sources}
    applicable = bool(expected) and all(
        source.id in records
        and records[source.id].version == source.version
        and records[source.id].content_digest == source.digest
        for source in record.sources
    )
    covered: set[str] = set()
    boundary = 0
    if applicable:
        for position, message in enumerate(messages):
            identifier = observer.source_aliases.get(message.id or "", message.id or "")
            sources = observer.input_source_groups.get(message.id or "", [])
            if not sources and identifier in records:
                current = records[identifier]
                sources = [
                    ContextSource(
                        id=current.id, version=current.version, digest=current.content_digest
                    )
                ]
            if not sources or any(expected.get(source.id) != source for source in sources):
                break
            covered.update(source.id for source in sources)
            if covered == expected.keys():
                boundary = position + 1
                break
    if not boundary or boundary == len(messages):
        observer.context_diagnostics.append(
            Diagnostic(
                code="context_manual_summary_not_applicable",
                severity="info",
                message="The selected manual summary does not match an input prefix; "
                "preserve this input.",
                details={"artifact_id": record.artifact_id},
            )
        )
        return messages
    try:
        native = await load_summary(artifacts, record)
    except Exception:
        observer.context_diagnostics.append(
            Diagnostic(
                code="manual_summary_unavailable",
                severity="warning",
                message="The selected manual summary cannot be verified; preserve original input.",
                details={"artifact_id": record.artifact_id},
            )
        )
        return messages
    observer.input_source_groups[native.id or ""] = record.sources
    observer.context_diagnostics.append(
        Diagnostic(
            code="context_manual_summary_applied",
            severity="info",
            message="The explicitly selected summary replaces its exact prefix "
            "at this model boundary.",
            details={"artifact_id": record.artifact_id},
        )
    )
    return [native, *messages[boundary:]]
