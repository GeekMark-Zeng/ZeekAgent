"""Plan compression over whole message groups using user turns and the actual token budget."""

from dataclasses import dataclass
from typing import Literal

from zeekagent.domain.context_compression import ContextSettings


@dataclass(frozen=True)
class ContextGroup:
    key: str
    turn_ids: tuple[str, ...]
    tokens: int
    pinned: bool = False
    user_input: bool = False


@dataclass(frozen=True)
class CompressionPlan:
    retained: tuple[ContextGroup, ...]
    summarized: tuple[ContextGroup, ...] = ()
    fact_group_ids: tuple[str, ...] = ()
    summary_token_budget: int = 0
    blocked: Literal["pinned_context_too_large", "protected_context_too_large"] | None = None


def partition_context(
    groups: tuple[ContextGroup, ...],
    *,
    current_turn_id: str,
    input_limit: int,
    overhead_tokens: int,
    output_reserve: int,
    summary_output_limit: int,
    settings: ContextSettings,
    force: bool = False,
) -> CompressionPlan:
    if (
        input_limit <= 0
        or min(overhead_tokens, output_reserve) < 0
        or summary_output_limit <= 0
        or len({group.key for group in groups}) != len(groups)
        or any(group.tokens < 0 or not group.turn_ids for group in groups)
    ):
        raise ValueError("Compression requires unique complete groups and valid token limits.")
    if not groups:
        return CompressionPlan(groups)
    turn_ids = list(dict.fromkeys(turn for group in groups for turn in group.turn_ids))
    if current_turn_id not in turn_ids:
        raise ValueError("The active user turn is absent from the projection.")
    budget = input_limit - overhead_tokens - output_reserve
    pinned_tokens = sum(group.tokens for group in groups if group.pinned)
    if pinned_tokens > budget:
        return CompressionPlan(groups, blocked="pinned_context_too_large")
    total = sum(group.tokens for group in groups)
    if not force and (
        not settings.automatic_compression
        or total + overhead_tokens + output_reserve < input_limit * settings.trigger_fraction
    ):
        return CompressionPlan(groups)
    protected = {
        group.key
        for group in groups
        if group.pinned or (group.user_input and current_turn_id in group.turn_ids)
    } | {groups[-1].key}
    minimum = sum(group.tokens for group in groups if group.key in protected)
    if minimum == total and total <= budget:
        return CompressionPlan(groups)
    if minimum >= budget:
        return CompressionPlan(groups, blocked="protected_context_too_large")
    summary_budget = min(settings.summary_max_output_tokens, summary_output_limit, budget - minimum)
    positions = {turn: index for index, turn in enumerate(turn_ids)}
    recent_start = max(0, len(turn_ids) - settings.recent_turns)
    fact_start = max(0, len(turn_ids) - settings.fact_boundary_turns)
    recent = {
        group.key
        for group in groups
        if max(positions[turn] for turn in group.turn_ids) >= recent_start
    }
    retain = {group.key for group in groups if group.key in recent or group.key in protected}
    retained_tokens = sum(group.tokens for group in groups if group.key in retain)
    for group in groups:
        if retained_tokens + summary_budget <= budget:
            break
        if group.key in retain and group.key not in protected:
            retain.remove(group.key)
            retained_tokens -= group.tokens
    summarized = tuple(group for group in groups if group.key not in retain)
    if not summarized:
        return CompressionPlan(groups)
    return CompressionPlan(
        retained=tuple(group for group in groups if group.key in retain),
        summarized=summarized,
        fact_group_ids=tuple(
            group.key
            for group in summarized
            if max(positions[turn] for turn in group.turn_ids) < fact_start
        ),
        summary_token_budget=summary_budget,
    )
