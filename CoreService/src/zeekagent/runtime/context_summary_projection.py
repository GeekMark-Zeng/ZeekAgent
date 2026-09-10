"""Recover summary provenance and expand newly pinned sources from immutable history."""

import json
from collections.abc import Mapping
from typing import cast

from langchain_core.messages import AnyMessage

from zeekagent.application.artifacts import ArtifactService
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ModelProfile
from zeekagent.domain.resources import Message
from zeekagent.runtime.context import ContextAssembler
from zeekagent.runtime.context_records import ContextRecord, hydrate_records
from zeekagent.runtime.mcp_content import McpResultLoader
from zeekagent.runtime.model_observer import ModelObserver


async def restore_summary_sources(
    messages: list[AnyMessage],
    *,
    artifacts: ArtifactService,
    session_id: str,
    records: Mapping[str, Message | ContextRecord],
    pinned: set[str],
    observer: ModelObserver,
    profile: ModelProfile,
    max_projection_bytes: int = 16 * 1024 * 1024,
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
        if not pinned.intersection(item.id for item in sources):
            projected.append(message)
            continue
        selected: list[Message | ContextRecord] = []
        for source in sources:
            record = records.get(source.id)
            if (
                record is None
                or record.version != source.version
                or record.content_digest != source.digest
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "A pinned summary source cannot be restored exactly.",
                    409,
                )
            selected.append(record)
        expanded = await hydrate_records(artifacts.database, selected, max_projection_bytes)
        restored = await ContextAssembler(
            artifacts.database,
            image_loader=artifacts.image_input,
            tool_loader=McpResultLoader(artifacts),
            max_projection_bytes=max_projection_bytes,
        ).project(expanded, profile, protected_ids={item.id for item in sources})
        if set(restored.source_ids) != {item.id for item in sources}:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "The selected model cannot represent the pinned summary sources.",
                422,
            )
        observer.source_aliases.update(restored.source_aliases)
        observer.message_sources.extend(restored.message_sources)
        projected.extend(cast(list[AnyMessage], restored.messages))
    return projected
