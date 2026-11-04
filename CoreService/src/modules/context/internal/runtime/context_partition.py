"""Plan compression over complete groups and physical model capacity."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil
from typing import Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from zeekagent.domain.context_compression import ContextSettings
from zeekagent.modules.context.internal.runtime.context_plan import (
    ContextPressure,
    context_pressure,
)


def runtime_context(message: BaseMessage) -> bool:
    return bool(
        message.additional_kwargs.get("zeek_runtime_context")
        or message.additional_kwargs.get("zeek_summary_artifact")
    )


def protected_message(message: BaseMessage, messages: Sequence[BaseMessage]) -> bool:
    """Keep real user input and runtime mail not yet consumed by a model verbatim."""
    if not isinstance(message, HumanMessage):
        return False
    if message.additional_kwargs.get("zeek_runtime_context") in {
        "restored_history",
        "quoted_history",
    }:
        return False
    if not runtime_context(message):
        return True
    for candidate in reversed(messages):
        if candidate is message:
            return True
        if isinstance(candidate, AIMessage):
            return False
    return False


@dataclass(frozen=True)
class ContextGroup:
    key: str
    turn_ids: tuple[str, ...]
    tokens: int
    user_input: bool = False
    protected: bool = False
    summary: bool = False
    relevance: int = 0


@dataclass(frozen=True)
class CompressionPlan:
    retained: tuple[ContextGroup, ...]
    summarized: tuple[ContextGroup, ...] = ()
    estimated_summary_tokens: int = 0
    blocked: Literal["protected_context_too_large"] | None = None
    pressure: ContextPressure | None = None


def partition_context(
    groups: tuple[ContextGroup, ...],
    *,
    current_turn_id: str,
    input_limit: int,
    overhead_tokens: int,
    settings: ContextSettings,
    force: bool = False,
    estimate_error_ratio: float | None = None,
    estimated_summary_ratio: float = 0.2,
    image_adjustment: int = 0,
) -> CompressionPlan:
    if (
        input_limit <= 0
        or overhead_tokens < 0
        or not 0 < estimated_summary_ratio < 1
        or len({group.key for group in groups}) != len(groups)
        or any(group.tokens < 0 or not group.turn_ids for group in groups)
    ):
        raise ValueError("Compression requires unique complete groups and valid token limits.")
    if not groups:
        return CompressionPlan(groups)
    if not any(current_turn_id in group.turn_ids for group in groups):
        raise ValueError("The active user turn is absent from the projection.")
    total = sum(group.tokens for group in groups) + overhead_tokens
    limit = input_limit
    pressure = context_pressure(
        total + image_adjustment,
        limit,
        [group.tokens for group in groups if not group.user_input and not group.summary],
        estimate_error_ratio=estimate_error_ratio,
    )
    protected = {
        group.key
        for group in groups
        if group.protected
        or group.summary
        or (group.user_input and current_turn_id in group.turn_ids)
    } | {groups[-1].key}
    minimum = overhead_tokens + sum(group.tokens for group in groups if group.key in protected)
    if not force and (not settings.automatic_compression or not pressure.needs_compaction):
        return CompressionPlan(groups, pressure=pressure)
    if minimum > limit:
        return CompressionPlan(groups, blocked="protected_context_too_large", pressure=pressure)
    segments: list[list[ContextGroup]] = []
    current: list[ContextGroup] = []
    for group in groups:
        eligible = group.key not in protected and (group.relevance == 0 or total > limit or force)
        if not eligible or (current and current[-1].relevance != group.relevance):
            current = []
        if eligible:
            if not current:
                current = []
                segments.append(current)
            current.append(group)
    # Each separated segment needs its own source-bound summary. Prefer the
    # largest useful segments while retaining the original order in the result.
    segments.sort(key=lambda segment: (segment[0].relevance, -sum(g.tokens for g in segment)))
    text_target = max(0, pressure.target - image_adjustment)
    target = min(text_target, total // 2) if force else text_target
    target = max(minimum, target)
    selected: set[str] = set()
    selected_tokens = 0
    estimate = 0
    for segment in segments:
        if selected and total - selected_tokens + estimate <= target:
            break
        tokens = sum(group.tokens for group in segment)
        if tokens <= 64 + ceil(tokens * estimated_summary_ratio):
            continue
        previous_estimate = estimate
        segment_tokens = 0
        for group in segment:
            selected.add(group.key)
            selected_tokens += group.tokens
            segment_tokens += group.tokens
            # Forecast only; actual summaries remain untruncated and measured.
            estimate = previous_estimate + 64 + ceil(segment_tokens * estimated_summary_ratio)
            if total - selected_tokens + estimate <= target:
                break
    if selected_tokens <= estimate:
        selected.clear()
        estimate = 0
    return CompressionPlan(
        retained=tuple(group for group in groups if group.key not in selected),
        summarized=tuple(group for group in groups if group.key in selected),
        estimated_summary_tokens=estimate,
        pressure=pressure,
    )
