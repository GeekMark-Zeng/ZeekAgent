"""Turn tiers are soft retention targets while pins and complete groups remain protected."""

from zeekagent.domain.context_compression import ContextSettings
from zeekagent.runtime.context_partition import ContextGroup, partition_context


def plan(groups, **limits):
    return partition_context(
        tuple(groups),
        current_turn_id="59",
        input_limit=10000,
        overhead_tokens=100,
        output_reserve=100,
        summary_output_limit=1000,
        settings=ContextSettings(),
        force=True,
        **limits,
    )


def test_turn_tiers_count_user_turns_instead_of_messages():
    groups = [
        ContextGroup(f"{turn}-{message}", (str(turn),), 20, user_input=message == 0)
        for turn in range(60)
        for message in range(3)
    ]
    result = plan(groups)
    assert len(result.retained) == 20 * 3
    assert len(result.summarized) == 40 * 3
    assert len(result.fact_group_ids) == 10 * 3
    assert all(int(group.turn_ids[0]) >= 40 for group in result.retained)


def test_actual_budget_shortens_recent_window_without_splitting_groups_or_losing_pins():
    groups = [
        ContextGroup(str(turn), (str(turn),), 600, pinned=turn == 0, user_input=True)
        for turn in range(60)
    ]
    result = plan(groups)
    assert result.blocked is None
    assert groups[0] in result.retained and groups[-1] in result.retained
    assert len(result.retained) < 20
    assert sum(group.tokens for group in result.retained) + result.summary_token_budget <= 9800
    assert set(result.retained).isdisjoint(result.summarized)
    assert set(result.retained) | set(result.summarized) == set(groups)


def test_oversized_pin_blocks_without_planning_a_summary():
    result = plan(
        [
            ContextGroup("pinned", ("0",), 9900, pinned=True),
            ContextGroup("user", ("59",), 10, user_input=True),
        ]
    )
    assert result.blocked == "pinned_context_too_large"
    assert result.summarized == ()


def test_small_context_does_not_trigger_automatic_compression():
    groups = (ContextGroup("user", ("59",), 20, user_input=True),)
    result = partition_context(
        groups,
        current_turn_id="59",
        input_limit=10000,
        overhead_tokens=100,
        output_reserve=100,
        summary_output_limit=1000,
        settings=ContextSettings(),
    )
    assert result.retained == groups and result.summarized == () and result.blocked is None


def test_protected_context_that_exactly_fits_does_not_require_an_impossible_summary():
    groups = (ContextGroup("user", ("59",), 9800, pinned=True, user_input=True),)
    result = plan(groups)
    assert result.blocked is None
    assert result.retained == groups and result.summarized == ()
