"""Freeze bounded, source-older facts before asking a model to identify replacements."""

from langchain_core.messages import HumanMessage
from langchain_core.messages.utils import count_tokens_approximately
from pydantic import JsonValue

from zeekagent.domain.memories import Memory
from zeekagent.domain.memory_extraction import MemoryExtractionPayload
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.memory.internal.application.memories import MemoryService


def describe(memory: Memory) -> dict[str, JsonValue]:
    return {
        "id": memory.id,
        "content": memory.content,
        "scope": memory.scope,
        "category": memory.category,
        "updated_at": memory.updated_at.isoformat(),
    }


async def candidates(
    service: MemoryService, payload: MemoryExtractionPayload, source_ids: set[str], budget: int
) -> list[Memory]:
    records = [item for item in payload.messages if item.id in source_ids]
    query = " ".join(
        block.text
        for item in records
        if item.role == "user"
        for block in item.content_blocks
        if block.type == "text" and block.text
    ).strip()
    if not query:
        return []
    newest_source = max(item.created_at for item in records)
    found = await service.relevant(
        query[:8192], payload.configuration.workspace_id, 10, keyword_only=True
    )
    selected: list[Memory] = []
    for item in found:
        if item.updated_at >= newest_source or item.status != "active":
            continue
        serialized = canonical_json([describe(memory) for memory in [*selected, item]])
        if count_tokens_approximately([HumanMessage(content=serialized)]) <= budget:
            selected.append(item)
    return selected
