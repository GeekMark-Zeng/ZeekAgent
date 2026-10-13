"""Recover summary provenance from immutable artifacts."""

import json

from langchain_core.messages import AnyMessage

from zeekagent.application.artifacts import ArtifactService
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.runtime.model_observer import ModelObserver


async def restore_summary_sources(
    messages: list[AnyMessage],
    *,
    artifacts: ArtifactService,
    session_id: str,
    observer: ModelObserver,
) -> list[AnyMessage]:
    projected: list[AnyMessage] = []
    for message in messages:
        identifier = message.additional_kwargs.get("zeek_summary_artifact")
        if not isinstance(identifier, str):
            projected.append(message)
            continue
        artifact, data = await artifacts.content(identifier)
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
        observer.input_source_groups[message.id or ""] = sources
        projected.append(message)
    return projected
