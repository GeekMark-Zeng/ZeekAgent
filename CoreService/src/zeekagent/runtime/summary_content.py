"""Quote historical media as source references instead of encoded bytes or invented captions."""

from collections.abc import Mapping
from typing import Any

from langchain_core.messages import AnyMessage
from pydantic import JsonValue

from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.providers import ModelProfile
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import canonical_json
from zeekagent.runtime.context_records import ContextRecord


def quoted_history_profile(configuration: RunConfiguration) -> ModelProfile:
    """Validate quoted history structure without granting model or tool capabilities."""
    assert configuration.model_binding is not None
    profile = configuration.model_binding.profile
    return (
        profile.model_copy(update={"vision": True, "image_media_types": [], "tool_calling": True})
        if configuration.file_tool_version >= 32
        else profile
    )


def quoted_summary_message(
    message: AnyMessage,
    sources: list[ContextSource],
    records: Mapping[str, Message | ContextRecord],
) -> dict[str, Any]:
    value = message.model_dump(mode="json", exclude={"artifact", "response_metadata"})
    if not isinstance(value["content"], list):
        return value
    references: list[JsonValue] = [
        {
            "message_id": source.id,
            "message_version": source.version,
            "message_digest": source.digest,
            "artifact_ids": artifact_ids(records.get(source.id)),
        }
        for source in sources
    ]
    value["content"] = [
        {
            "type": "text",
            "text": "[Image reference; visual content is not supplied: "
            + canonical_json(
                {"native_message_id": message.id, "content_index": index, "sources": references}
            )
            + "]",
        }
        if isinstance(block, dict) and block.get("type") in {"image", "image_url", "input_image"}
        else block
        for index, block in enumerate(value["content"])
    ]
    return value


def artifact_ids(record: Message | ContextRecord | None) -> list[JsonValue]:
    if isinstance(record, ContextRecord):
        return list(record.artifact_ids)
    return (
        [block.artifact_id for block in record.content_blocks if block.artifact_id is not None]
        if record is not None
        else []
    )
