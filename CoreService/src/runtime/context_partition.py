"""Plan compression over whole message groups using user turns and the actual token budget."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from zeekagent.domain.context_compression import ContextSettings

ULTRABUILD_WORKING_INPUT_LIMIT = 65536


def runtime_context(message: BaseMessage) -> bool:
    return bool(
        message.additional_kwargs.get("zeek_runtime_context")
        or message.additional_kwargs.get("zeek_summary_artifact")
    )


def protected_message(message: BaseMessage, messages: Sequence[BaseMessage]) -> bool:
    """Keep real user input and runtime mail not yet consumed by a model verbatim."""
    if not isinstance(message, HumanMessage):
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


@dataclass(frozen=True)
class CompressionPlan:
    retained: tuple[ContextGroup, ...]
    summarized: tuple[ContextGroup, ...] = ()
    fact_group_ids: tuple[str, ...] = ()
    summary_token_budget: int = 0
    blocked: Literal["protected_context_too_large"] | None = None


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
    working_input_limit: int | None = None,
) -> CompressionPlan:
    if (
        input_limit <= 0
        or min(overhead_tokens, output_reserve) < 0
        or summary_output_limit <= 0
        or (working_input_limit is not None and working_input_limit <= 0)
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
    working_limit = min(input_limit, working_input_limit or input_limit)
    total = sum(group.tokens for group in groups)
    protected = {
        group.key for group in groups if group.user_input and current_turn_id in group.turn_ids
    } | {groups[-1].key}
    minimum = sum(group.tokens for group in groups if group.key in protected)
    trigger = input_limit * settings.trigger_fraction
    working_target: int | None = None
    if working_limit < input_limit:
        nominal_target = int(working_limit * min(0.75, settings.trigger_fraction * 0.9))
        headroom = max(1.0, working_limit * settings.trigger_fraction - nominal_target)
        # A large immutable assignment cannot be summarized away. Raise both target and
        # trigger around that floor so a freshly created summary is not summarized again
        # on the next model call. Growth must consume the headroom before another pass.
        working_target = max(
            nominal_target,
            minimum
            + overhead_tokens
            + output_reserve
            + min(settings.summary_max_output_tokens, summary_output_limit),
        )
        trigger = min(input_limit, working_target + headroom)
    projected_total = total + overhead_tokens + output_reserve
    below_trigger = projected_total < trigger
    if working_target is not None and trigger == input_limit:
        # If protected input leaves no compression headroom, an exact fit is still valid.
        # Rewriting its existing summary cannot create the missing space for future turns.
        below_trigger = projected_total <= input_limit
    if not force and (not settings.automatic_compression or below_trigger):
        return CompressionPlan(groups)
    if minimum == total and total <= budget:
        return CompressionPlan(groups)
    if minimum >= budget:
        return CompressionPlan(groups, blocked="protected_context_too_large")
    if working_target is not None:
        # Adaptive working targets never enlarge the model's actual input allowance.
        budget = min(budget, working_target - overhead_tokens - output_reserve)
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
