"""Model capacity and native parameter semantics."""

import pytest

from tests.integration.test_models import binding
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_partition import (
    ContextGroup,
    partition_context,
)
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.model_capacity import requested_input_capacity, requested_output_tokens
from zeekagent.domain.providers import ModelProfile


@pytest.mark.parametrize(
    "field", [None, "max_tokens", "max_completion_tokens", "max_output_tokens"]
)
def test_native_requests_keep_full_declared_capacity_across_protocols(field):
    profile = binding("openai_chat").profile.model_copy(
        update={
            "context_window_tokens": 1000000,
            "max_output_tokens": 384000,
            "reasoning": True,
            "reasoning_effort": "high",
        }
    )
    parameters = {field: profile.max_output_tokens} if field else {}
    assert requested_output_tokens(profile, parameters) == profile.max_output_tokens
    assert requested_input_capacity(profile, parameters) == profile.input_token_limit == 616000


def test_fitting_work_uses_available_input():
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
    assert requested_output_tokens(profile, {}) == 4000
    assert requested_input_capacity(profile, {"max_tokens": 2000}) == (
        8000 if kind == "shared" else 10000
    )
