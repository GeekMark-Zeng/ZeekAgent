"""Availability validation uses declared model capacity instead of application quotas."""

import pytest

from tests.integrations.test_models import binding
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.model_budgets import OutputBudgetPolicy, requested_input_capacity
from zeekagent.domain.providers import ModelProfile
from zeekagent.modules.context.internal.runtime.context_partition import (
    ContextGroup,
    partition_context,
)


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


def test_fitting_work_uses_available_input_without_a_fixed_working_quota():
    groups = (
        ContextGroup("history", ("old",), 80000),
        ContextGroup("request", ("current",), 1000, user_input=True),
    )
    result = partition_context(
        groups,
        current_turn_id="current",
        input_limit=616000,
        overhead_tokens=1000,
        settings=ContextSettings(),
    )
    assert result.retained == groups
    assert result.summarized == ()


@pytest.mark.parametrize("kind, expected", [("shared", 6000), ("input", 10000)])
def test_capacity_uses_declared_window_semantics_without_reducing_output(kind, expected):
    profile = ModelProfile.model_validate(
        {
            **binding("openai_chat").profile.model_dump(mode="json"),
            "context_window_tokens": 10000,
            "max_output_tokens": 4000,
            "context_window_kind": kind,
        }
    )
    assert profile.input_token_limit == expected
    assert requested_input_capacity(profile, {}) == expected
    assert OutputBudgetPolicy().tokens(profile) == 4000
    assert requested_input_capacity(profile, {"max_tokens": 2000}) == (
        8000 if kind == "shared" else 10000
    )
