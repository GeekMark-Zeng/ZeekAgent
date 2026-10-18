"""Availability validation uses declared model capacity instead of application quotas."""

import pytest

from tests.integrations.test_models import binding
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.model_budgets import OutputBudgetPolicy
from zeekagent.runtime.context_partition import ContextGroup, partition_context


@pytest.mark.parametrize("purpose", ["agent", "intent", "summary", "job", "probe"])
def test_every_model_purpose_can_use_the_declared_output_capacity(purpose):
    profile = binding("openai_chat").profile.model_copy(
        update={
            "context_window_tokens": 1000000,
            "max_output_tokens": 384000,
            "reasoning": True,
            "reasoning_effort": "high",
        }
    )
    policy = OutputBudgetPolicy(purpose)
    assert policy.tokens(profile) == profile.max_output_tokens
    assert policy.input_limit(profile) == 616000


def test_compression_uses_available_model_input_without_an_early_threshold():
    groups = (
        ContextGroup("history", ("old",), 80000),
        ContextGroup("request", ("current",), 1000, user_input=True),
    )
    result = partition_context(
        groups,
        current_turn_id="current",
        input_limit=616000,
        overhead_tokens=1000,
        output_reserve=0,
        summary_output_limit=384000,
        settings=ContextSettings(),
    )
    assert result.retained == groups
    assert result.summarized == ()
