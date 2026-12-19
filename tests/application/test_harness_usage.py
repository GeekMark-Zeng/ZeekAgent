"""Provider sub-counts and per-attempt composition must not change billed totals."""

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    reported_usage,
)
from zeekagent.adapters.engines.langgraph.ports.internal.runtime.context_limits import (
    estimate_input,
)
from zeekagent.adapters.storage.internal.application.request_metrics import request_metrics
from zeekagent.adapters.storage.internal.application.usage import aggregate_usage
from zeekagent.domain.runs import Usage


def response(**detail):
    return AIMessage(
        content="Ok",
        usage_metadata={
            "input_tokens": 120,
            "output_tokens": 20,
            "total_tokens": 140,
            **detail,
        },
    )


def test_cache_and_reasoning_are_subcounts_of_the_suppliers_usage():
    actual = reported_usage(
        response(
            input_token_details={"cache_read": 50, "cache_creation": 12},
            output_token_details={"reasoning": 7},
        )
    )
    combined = aggregate_usage([actual, actual])
    assert combined.cache_read_tokens == 100
    assert combined.cache_creation_tokens == 24
    assert combined.reasoning_tokens == 14
    assert (combined.input_tokens, combined.output_tokens, combined.total_tokens) == (240, 40, 280)


def test_explicit_zero_is_distinct_from_unreported_cache_usage():
    measured = reported_usage(response(input_token_details={"cache_read": 0}))
    assert measured.cache_read_tokens == 0
    assert measured.cache_creation_tokens is None
    combined = aggregate_usage([measured, reported_usage(response())])
    assert combined.cache_read_tokens is None
    assert combined.total_tokens == 280
    assert "cache_read_tokens" not in Usage().model_dump(mode="json")


def test_invalid_cache_observations_do_not_invalidate_a_successful_response():
    actual = reported_usage(
        response(
            input_token_details={"cache_read": 125, "cache_creation": -1},
            output_token_details={"reasoning": 21},
        )
    )
    assert actual.total_tokens == 140
    assert (
        actual.cache_read_tokens is actual.cache_creation_tokens is actual.reasoning_tokens is None
    )


def test_tool_result_breakdown_preserves_the_dispatch_estimate():
    messages = [
        [
            SystemMessage(content="Run a test"),
            HumanMessage(content="Please check"),
            ToolMessage(content="Long test result " * 50, tool_call_id="run"),
        ]
    ]
    before = estimate_input(messages, {})
    measured = estimate_input(messages, {}, measure_results=True)
    details = measured.diagnostic().details
    assert before.total == measured.total
    assert 0 < details["tool_result_tokens"] < details["conversation_tokens"]
    assert details["system_tokens"] + details["conversation_tokens"] == measured.total


def test_request_report_deduplicates_replays_and_separates_actor_from_activity():
    first = ("a", False, {"total_tokens": 100}, {"tool_tokens": 55, "activity": "implementation"})
    second = ("b", True, {"total_tokens": 9}, {"tool_tokens": 1, "activity": "report_correction"})
    result = request_metrics([first, second, first])
    assert result["requests"] == 2
    assert result["actor"]["main"]["total_tokens"] == 100
    assert result["actor"]["child"]["total_tokens"] == 9
    assert result["activity"]["report_correction"]["total_tokens"] == 9
    assert result["input_estimates"]["tool_tokens"] == 56
    assert result["input_estimates"]["system_tokens"] is None


def test_missing_telemetry_never_turns_into_a_free_model_call():
    result = request_metrics([("a", False, {"total_tokens": 25}, {}), ("b", False, {}, {})])
    assert result["actor"]["main"]["total_tokens"] is None
    assert result["activity"]["unknown"]["requests"] == 2
