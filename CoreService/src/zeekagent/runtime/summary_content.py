"""Quote historical media as source references instead of encoded bytes or invented captions."""

from typing import Any

from langchain_core.messages import AnyMessage
from pydantic import JsonValue

from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.resources import Message
from zeekagent.domain.serialization import canonical_json


def quoted_summary_message(
    message: AnyMessage, sources: list[ContextSource], records: dict[str, Message]
) -> dict[str, Any]:
    value = message.model_dump(mode="json", exclude={"artifact", "response_metadata"})
    if not isinstance(value["content"], list):
        return value
    references: list[JsonValue] = [
        {
            "message_id": source.id,
            "message_version": source.version,
            "message_digest": source.digest,
            "artifact_ids": [
                block.artifact_id
                for block in records[source.id].content_blocks
                if block.artifact_id is not None
            ]
            if source.id in records
            else [],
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
