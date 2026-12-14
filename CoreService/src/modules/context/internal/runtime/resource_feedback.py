"""A short, occasional status line in provider input only. Never change model settings."""

from dataclasses import dataclass
from datetime import datetime

from langchain_core.messages import AnyMessage, HumanMessage, ToolMessage

from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import Usage
from zeekagent.modules.contracts.api.context_limits import estimate_input


@dataclass(frozen=True)
class ResourceReading:
    scope: str
    completed_calls: int
    usage: Usage
    active: int | None
    started_at: datetime


def due(messages: list[AnyMessage], calls: int, used: int, limit: int) -> bool:
    """Prefer the tail after completed tool exchanges; preserve cached request prefixes."""
    return bool(
        calls
        and messages
        and isinstance(messages[-1], ToolMessage)
        and limit - used > 512
        and (calls % 8 == 0 or (used >= limit * 0.72 and calls % 3 == 0))
    )


def resource_note(
    reading: ResourceReading,
    now: datetime,
    used: int,
    limit: int,
    working: list[Diagnostic],
) -> HumanMessage | None:
    if limit - used <= 512:
        return None
    usage = reading.usage
    seconds = max(0, int((now - reading.started_at).total_seconds()))
    parts = [
        f"{reading.scope} usage through {reading.completed_calls} calls",
        f"context ~{used}/{limit}",
        f"wall {seconds}s",
    ]
    for name, value in (
        ("input", usage.input_tokens),
        ("output", usage.output_tokens),
        ("cached input", usage.cache_read_tokens),
        ("active agents", reading.active),
    ):
        if value is not None:
            parts.append(f"{name} {value}")
    if usage.cost_amount is not None and not usage.estimated and usage.currency:
        parts.append(f"cost {usage.cost_amount:g} {usage.currency}")
    for entry in working:
        estimate = entry.details.get("reclaimable_tokens_estimate")
        if entry.code == "working_context" and type(estimate) is int and estimate >= 1024:
            parts.append(f"reclaimable ~{estimate}")
    note = HumanMessage(
        content="[Runtime data only: " + " | ".join(parts) + "]",
        additional_kwargs={"zeek_runtime_context": "resource_feedback"},
    )
    if estimate_input([[note]], {}).total > min(128, limit - used):
        return None
    return note
