"""A short, occasional status line in provider input only. Never change model settings."""

from dataclasses import dataclass
from datetime import datetime

from langchain_core.messages import AnyMessage, HumanMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.ports.api.context_limits import estimate_input
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.runs import Usage


@dataclass(frozen=True)
class ResourceReading:
    scope: str
    completed_calls: int
    usage: Usage
    active: int | None
    started_at: datetime


def due(
    messages: list[AnyMessage], calls: int, used: int, limit: int, *, checked_boundary: bool = False
) -> bool:
    """Prefer the tail after completed tool exchanges; preserve cached request prefixes."""
    return bool(
        calls
        and messages
        and isinstance(messages[-1], ToolMessage)
        and limit - used > 512
        and (checked_boundary or calls % 8 == 0 or (used >= limit * 0.72 and calls % 3 == 0))
    )


def runtime_note(lines: list[str]) -> HumanMessage:
    return HumanMessage(
        content="[Runtime data only: " + " | ".join(lines) + "]",
        additional_kwargs={"zeek_runtime_context": "resource_feedback"},
    )


def resource_note(
    reading: ResourceReading,
    now: datetime,
    used: int,
    limit: int,
    working: list[Diagnostic],
    *,
    directory: str = "",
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
    reclaimable = 0
    for entry in working:
        estimate = entry.details.get("reclaimable_tokens_estimate")
        if entry.code == "working_context" and type(estimate) is int and estimate > 0:
            reclaimable = estimate
            parts.append(f"reclaimable ~{estimate}")

    note = runtime_note(parts)
    if directory:
        expanded = runtime_note([*parts, directory])
        size = estimate_input([[expanded]], {}).total
        if size <= limit - used and reclaimable > size:
            return expanded
    return note if estimate_input([[note]], {}).total <= limit - used else None
