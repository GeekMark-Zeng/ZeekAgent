"""Adopt an explicitly applied manual summary at a compatible conversation model boundary."""

from collections.abc import Mapping

from langchain_core.messages import AnyMessage
from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_summaries import load_summary
from zeekagent.domain.context_summaries import ContextSummaryRecord
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.persistence.summary_tables import context_summaries
from zeekagent.runtime.context_records import ContextRecord
from zeekagent.runtime.model_observer import ModelObserver


def supports_live_compression(configuration: RunConfiguration) -> bool:
    return (
        configuration.file_tool_version >= 25
        and configuration.workflow is None
        and configuration.replay_preview_id is None
        and configuration.parent_agent_binding is None
    )


async def adopt_manual_summary(
    artifacts: ArtifactService,
    run: Run,
    configuration: RunConfiguration,
    observer: ModelObserver,
    records: Mapping[str, Message | ContextRecord],
    pinned: set[str],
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
    async with artifacts.database.engine.connect() as connection:
        raw = await connection.scalar(
            select(context_summaries.c.snapshot_json)
            .where(
                context_summaries.c.session_id == run.session_id,
                context_summaries.c.context_epoch == configuration.context_epoch,
                context_summaries.c.kind == "manual",
                context_summaries.c.active.is_(True),
            )
            .order_by(context_summaries.c.created_at.desc())
            .limit(1)
        )
    if raw is None:
        return messages
    record = ContextSummaryRecord.model_validate(raw)
    if any(
        item.additional_kwargs.get("zeek_summary_artifact") == record.artifact_id
        for item in messages
    ):
        return messages
    expected = {source.id: source for source in record.sources}
    applicable = (
        bool(expected)
        and not pinned.intersection(expected)
        and all(
            source.id in records
            and records[source.id].version == source.version
            and records[source.id].content_digest == source.digest
            for source in record.sources
        )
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
                message="The selected manual summary does not match an unpinned input prefix; "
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
