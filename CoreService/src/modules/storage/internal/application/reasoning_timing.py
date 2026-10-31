"""Attach service observations without changing stream fragment replay identities."""

from datetime import datetime

from zeekagent.domain.resources import ContentBlock


def observe_reasoning(block: ContentBlock, observed_at: datetime) -> ContentBlock:
    data = dict(block.data) if isinstance(block.data, dict) else {}
    saved = data.get("reasoning_timing")
    previous = saved if isinstance(saved, dict) else {}
    count = previous.get("fragment_count")
    timestamp = observed_at.isoformat()
    data["reasoning_timing"] = {
        "format": "zeek.reasoning-timing/1",
        "first_observed_at": previous.get("first_observed_at", timestamp),
        "last_observed_at": timestamp,
        "fragment_count": count + 1 if isinstance(count, int) else 1,
    }
    return block.model_copy(update={"data": data})


def complete_reasoning(block: ContentBlock, previous: ContentBlock | None) -> ContentBlock:
    """Only streamed service observations can populate the reserved timing field."""
    if block.type != "reasoning":
        return block
    data = dict(block.data) if isinstance(block.data, dict) else {}
    saved = previous.data if previous is not None and isinstance(previous.data, dict) else {}
    if "reasoning_timing" not in saved and "reasoning_timing" not in data:
        return block
    data.pop("reasoning_timing", None)
    if "reasoning_timing" in saved:
        data["reasoning_timing"] = saved["reasoning_timing"]
    return block.model_copy(update={"data": data or None})
