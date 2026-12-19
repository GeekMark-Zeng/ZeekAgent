"""Capacity forecasts are soft targets; current input and complete groups stay protected."""

import pytest

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_partition import (
    ContextGroup,
    partition_context,
)
from zeekagent.domain.context_compression import ContextSettings


def plan(groups, **limits):
    return partition_context(
        tuple(groups),
        current_turn_id="59",
        input_limit=9900,
        overhead_tokens=100,
        settings=ContextSettings(),
        force=True,
        **limits,
    )


def test_manual_selection_uses_complete_groups_instead_of_fixed_turn_counts():
    groups = [
        ContextGroup(f"{turn}-{message}", (str(turn),), 20, user_input=message == 0)
        for turn in range(60)
        for message in range(3)
    ]
    result = plan(groups)
    assert result.summarized
    assert groups[-1] in result.retained
    assert set(result.retained).isdisjoint(result.summarized)
    assert set(result.retained) | set(result.summarized) == set(groups)


def test_actual_budget_shortens_recent_window_without_splitting_groups_or_losing_current_input():
    groups = [ContextGroup(str(turn), (str(turn),), 600, user_input=True) for turn in range(60)]
    result = plan(groups)
    assert result.blocked is None
    assert groups[0] in result.summarized and groups[-1] in result.retained
    assert len(result.retained) < 20
    assert sum(group.tokens for group in result.retained) + result.estimated_summary_tokens <= 9800
    assert set(result.retained).isdisjoint(result.summarized)
    assert set(result.retained) | set(result.summarized) == set(groups)


def test_oversized_current_input_blocks_without_planning_a_summary():
    result = plan(
        [
            ContextGroup("large-input", ("59",), 9900, user_input=True),
            ContextGroup("user", ("59",), 10, user_input=True),
        ]
    )
    assert result.blocked == "protected_context_too_large"
    assert result.summarized == ()


def test_small_context_does_not_trigger_automatic_compression():
    groups = (ContextGroup("user", ("59",), 20, user_input=True),)
    result = partition_context(
        groups,
        current_turn_id="59",
        input_limit=9900,
        overhead_tokens=100,
        settings=ContextSettings(),
    )
    assert result.retained == groups and result.summarized == () and result.blocked is None


def test_protected_context_that_exactly_fits_does_not_require_an_impossible_summary():
    groups = (ContextGroup("user", ("59",), 9800, user_input=True),)
    result = plan(groups)
    assert result.blocked is None
    assert result.retained == groups and result.summarized == ()


def test_large_model_retains_context_above_the_removed_fixed_working_limit():
    groups = (ContextGroup("assignment", ("turn",), 1000, user_input=True),) + tuple(
        ContextGroup(str(index), ("turn",), 2000) for index in range(40)
    )
    result = partition_context(
        groups,
        current_turn_id="turn",
        input_limit=900000,
        overhead_tokens=4000,
        settings=ContextSettings(),
    )
    assert result.blocked is None
    assert result.retained == groups and result.summarized == ()


@pytest.mark.parametrize("input_limit", [128000, 616000])
def test_large_growth_prepares_space_near_real_input_capacity(input_limit):
    threshold = input_limit
    for delta in (-1, 0, 1):
        groups = (
            ContextGroup("history", ("old",), threshold - 600 + delta),
            ContextGroup("user", ("turn",), 100, user_input=True),
            ContextGroup("latest", ("turn",), 100),
        )
        result = partition_context(
            groups,
            current_turn_id="turn",
            input_limit=input_limit,
            overhead_tokens=400,
            settings=ContextSettings(),
        )
        assert result.blocked is None
        assert result.summarized == (groups[0],)
        assert result.retained == groups[1:]


def test_current_coordinator_mail_is_protected_until_a_model_has_seen_it():
    from langchain_core.messages import AIMessage, HumanMessage

    from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_partition import (
        protected_message,
    )

    actual_user = HumanMessage(content="Implement the game.")
    mail = HumanMessage(
        content="The accepted interface is ready.",
        additional_kwargs={"zeek_runtime_context": "task_mail"},
    )
    messages = [actual_user, mail]
    assert protected_message(actual_user, messages)
    assert protected_message(mail, messages)
    messages.append(AIMessage(content="I will use the accepted interface."))
    assert protected_message(actual_user, messages)
    assert not protected_message(mail, messages)


@pytest.mark.parametrize("protected_tokens", [1000, 70000])
def test_model_relative_capacity_leaves_headroom_without_resummarizing(protected_tokens):
    groups = (ContextGroup("assignment", ("turn",), protected_tokens, user_input=True),) + tuple(
        ContextGroup(f"result-{index}", ("turn",), 2000) for index in range(50)
    )
    options = {
        "current_turn_id": "turn",
        "input_limit": 100000,
        "overhead_tokens": 4000,
        "settings": ContextSettings(),
    }
    initial = partition_context(groups, **options)
    assert initial.summarized
    assert groups[0] in initial.retained and groups[-1] in initial.retained
    assert set(initial.retained) | set(initial.summarized) == set(groups)
    assert set(initial.retained).isdisjoint(initial.summarized)
    compacted = (
        ContextGroup("new-summary", ("turn",), initial.estimated_summary_tokens, summary=True),
        *initial.retained,
    )
    repeated = partition_context(compacted, **options)
    assert repeated.summarized == () and repeated.retained == compacted
    assert repeated.blocked is None


def test_protected_content_cannot_expand_past_the_model_input_limit():
    result = partition_context(
        (
            ContextGroup("prior-summary", ("turn",), 4096, summary=True),
            ContextGroup("assignment", ("turn",), 85000, user_input=True),
            ContextGroup("latest-result", ("turn",), 2000),
        ),
        current_turn_id="turn",
        input_limit=90000,
        overhead_tokens=4000,
        settings=ContextSettings(),
    )
    assert result.blocked == "protected_context_too_large" and result.summarized == ()


def test_protected_floor_and_prior_summary_exactly_fitting_window_do_not_repeat_compression():
    groups = (
        ContextGroup("prior-summary", ("turn",), 500, summary=True),
        ContextGroup("assignment", ("turn",), 85000, user_input=True),
        ContextGroup("latest-result", ("turn",), 500),
    )
    result = partition_context(
        groups,
        current_turn_id="turn",
        input_limit=90000,
        overhead_tokens=4000,
        settings=ContextSettings(),
    )
    assert result.retained == groups and result.summarized == () and result.blocked is None
