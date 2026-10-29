"""Recover summary provenance from immutable artifacts."""

import json
from collections.abc import Mapping

from langchain_core.messages import AnyMessage

from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.context.internal.runtime.context_records import (
    ContextRecord,
    context_records,
)
from zeekagent.modules.context.internal.runtime.summary_restore import restore_summary_history
from zeekagent.modules.execution.api.model_observer import ModelObserver
from zeekagent.modules.storage.api.artifacts import ArtifactService


async def restore_summary_sources(
    messages: list[AnyMessage],
    *,
    artifacts: ArtifactService,
    session_id: str,
    observer: ModelObserver,
    context_epoch: int | None = None,
    records: Mapping[str, ContextRecord] | None = None,
) -> list[AnyMessage]:
    if context_epoch is not None and records is None:
        async with artifacts.database.engine.connect() as connection:
            records = await context_records(connection, session_id, context_epoch)
    projected: list[AnyMessage] = []
    for message in messages:
        identifier = message.additional_kwargs.get("zeek_summary_artifact")
        if not isinstance(identifier, str):
            projected.append(message)
            continue
        try:
            artifact, data = await artifacts.content(identifier)
        except (ServiceError, OSError):
            if context_epoch is None:
                raise
            recovered, sources = await restore_summary_history(
                message,
                artifacts=artifacts,
                session_id=session_id,
                context_epoch=context_epoch,
            )
            observer.input_source_groups[recovered.id or ""] = sources
            observer.context_diagnostics.append(
                Diagnostic(
                    code="context_summary_restored",
                    severity="warning",
                    message="Unavailable summary restored from exact source versions "
                    "without tool replay.",
                    details={
                        "artifact_id": identifier,
                        "source_message_ids": [source.id for source in sources],
                    },
                )
            )
            projected.append(recovered)
            continue
        index = message.additional_kwargs.get("zeek_summary_index")
        if index is not None and (
            not isinstance(index, dict)
            or not isinstance(message.content, str)
            or index.get("projection_digest") != content_digest(message.content)
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The saved summary index was modified.", 409
            )
        if (
            artifact.origin.get("kind") != "context"
            or artifact.origin.get("purpose") != "summary"
            or artifact.origin.get("session_id") != session_id
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The summary artifact has another conversation scope.",
                409,
            )
        sources = [ContextSource.model_validate(item) for item in json.loads(data)["sources"]]
        if context_epoch is not None and (
            message.additional_kwargs.get("zeek_summary_epoch", context_epoch) != context_epoch
            or not sources
            or records is None
            or any(
                source.id not in records
                or (records[source.id].version, records[source.id].content_digest)
                != (source.version, source.digest)
                for source in sources
            )
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The checkpoint summary sources differ from the current context scope.",
                409,
            )
        observer.input_source_groups[message.id or ""] = sources
        projected.append(message)
    return projected
