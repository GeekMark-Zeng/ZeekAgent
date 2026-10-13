"""Turn tiers are soft targets; current input and complete groups stay protected."""

import pytest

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


def test_actual_budget_shortens_recent_window_without_splitting_groups_or_losing_current_input():
    groups = [ContextGroup(str(turn), (str(turn),), 600, user_input=True) for turn in range(60)]
    result = plan(groups)
    assert result.blocked is None
    assert groups[0] in result.summarized and groups[-1] in result.retained
    assert len(result.retained) < 20
    assert sum(group.tokens for group in result.retained) + result.summary_token_budget <= 9800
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
        input_limit=10000,
        overhead_tokens=100,
        output_reserve=100,
        summary_output_limit=1000,
        settings=ContextSettings(),
    )
    assert result.retained == groups and result.summarized == () and result.blocked is None


def test_protected_context_that_exactly_fits_does_not_require_an_impossible_summary():
    groups = (ContextGroup("user", ("59",), 9800, user_input=True),)
    result = plan(groups)
    assert result.blocked is None
    assert result.retained == groups and result.summarized == ()


def test_working_budget_summarizes_large_single_turn_before_model_window_is_full():
    groups = (ContextGroup("assignment", ("turn",), 1000, user_input=True),) + tuple(
        ContextGroup(str(index), ("turn",), 2000) for index in range(40)
    )
    result = partition_context(
        groups,
        current_turn_id="turn",
        input_limit=900000,
        overhead_tokens=4000,
        output_reserve=0,
        summary_output_limit=4096,
        settings=ContextSettings(),
        working_input_limit=65536,
    )
    assert result.blocked is None
    assert groups[0] in result.retained and groups[-1] in result.retained
    assert result.summarized
    assert sum(group.tokens for group in result.retained) + result.summary_token_budget <= 45152
    assert set(result.retained) | set(result.summarized) == set(groups)


def test_working_budget_expands_to_preserve_oversized_current_assignment():
    groups = (
        ContextGroup("assignment", ("turn",), 70000, user_input=True),
        ContextGroup("old-result", ("turn",), 12000),
        ContextGroup("latest-result", ("turn",), 2000),
    )
    result = partition_context(
        groups,
        current_turn_id="turn",
        input_limit=900000,
        overhead_tokens=4000,
        output_reserve=0,
        summary_output_limit=4096,
        settings=ContextSettings(),
        working_input_limit=65536,
    )
    assert result.blocked is None
    assert result.retained == (groups[0], groups[-1])
    assert result.summarized == (groups[1],)


def test_working_budget_keeps_current_coordinator_mail_until_a_model_has_seen_it():
    from langchain_core.messages import AIMessage, HumanMessage

    from zeekagent.runtime.context_partition import protected_message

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


def test_oversized_protected_assignment_does_not_resummarize_the_same_prior_summary():
    groups = (
        ContextGroup("prior-summary", ("turn",), 4096),
        ContextGroup("assignment", ("turn",), 70000, user_input=True),
        ContextGroup("latest-result", ("turn",), 2000),
    )
    result = partition_context(
        groups,
        current_turn_id="turn",
        input_limit=900000,
        overhead_tokens=4000,
        output_reserve=0,
        summary_output_limit=4096,
        settings=ContextSettings(summary_max_output_tokens=4096),
        working_input_limit=65536,
    )
    assert result.retained == groups
    assert result.summarized == ()
    assert result.blocked is None


@pytest.mark.parametrize("protected_tokens", [1000, 70000])
@pytest.mark.parametrize("trigger_fraction", [0.85, 0.5])
def test_working_budget_leaves_headroom_after_compressing_new_history(
    protected_tokens, trigger_fraction
):
    groups = (ContextGroup("assignment", ("turn",), protected_tokens, user_input=True),) + tuple(
        ContextGroup(f"result-{index}", ("turn",), 2000) for index in range(40)
    )
    options = {
        "current_turn_id": "turn",
        "input_limit": 900000,
        "overhead_tokens": 4000,
        "output_reserve": 0,
        "summary_output_limit": 4096,
        "settings": ContextSettings(
            summary_max_output_tokens=4096, trigger_fraction=trigger_fraction
        ),
        "working_input_limit": 65536,
    }
    initial = partition_context(groups, **options)
    assert initial.summarized
    assert groups[0] in initial.retained and groups[-1] in initial.retained
    compacted = (
        ContextGroup("new-summary", ("turn",), initial.summary_token_budget),
        *initial.retained,
    )
    repeated = partition_context(compacted, **options)
    assert repeated.summarized == ()
    assert repeated.retained == compacted
    assert repeated.blocked is None


def test_working_budget_never_expands_past_the_true_model_input_limit():
    result = partition_context(
        (
            ContextGroup("prior-summary", ("turn",), 4096),
            ContextGroup("assignment", ("turn",), 85000, user_input=True),
            ContextGroup("latest-result", ("turn",), 2000),
        ),
        current_turn_id="turn",
        input_limit=90000,
        overhead_tokens=4000,
        output_reserve=0,
        summary_output_limit=4096,
        settings=ContextSettings(summary_max_output_tokens=4096),
        working_input_limit=65536,
    )
    assert result.blocked == "protected_context_too_large"
    assert result.summarized == ()


def test_protected_floor_and_prior_summary_exactly_fitting_window_do_not_repeat_compression():
    groups = (
        ContextGroup("prior-summary", ("turn",), 500),
        ContextGroup("assignment", ("turn",), 85000, user_input=True),
        ContextGroup("latest-result", ("turn",), 500),
    )
    result = partition_context(
        groups,
        current_turn_id="turn",
        input_limit=90000,
        overhead_tokens=4000,
        output_reserve=0,
        summary_output_limit=4096,
        settings=ContextSettings(summary_max_output_tokens=4096),
        working_input_limit=65536,
    )
    assert result.retained == groups
    assert result.summarized == ()
    assert result.blocked is None
