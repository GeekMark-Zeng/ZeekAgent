"""Evaluation excludes observed model waiting without erasing concurrent work."""

from datetime import UTC, datetime, timedelta

from zeekagent.adapters.storage.internal.application.evaluation_metrics import evaluate_run


def stamp(seconds):
    return (datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)).isoformat()


def attempt(identifier, start, end, first_output, *, kind="model", status="succeeded", **extra):
    return {
        "id": identifier,
        "kind": kind,
        "status": status,
        "created_at": stamp(start),
        "updated_at": stamp(end),
        "output_performance": {
            "duration_ms": (end - start) * 1000,
            "first_output_ms": first_output * 1000 if first_output is not None else None,
            "observed_output_tokens": 0 if status == "failed" else 10,
        },
        **extra,
    }


def metric(attempts, *, events=None, elapsed=20000):
    return evaluate_run(
        {"id": "run", "status": "succeeded", "elapsed_ms": elapsed},
        attempts,
        {},
        [],
        [],
        [],
        run_events=events
        if events is not None
        else [
            {"at": stamp(0), "status": "running"},
            {"at": stamp(20), "status": "succeeded"},
        ],
    )["time_excluding_model_wait"]


def test_parallel_waits_are_unioned_and_concurrent_generation_and_tools_are_retained():
    first = attempt("a", 0, 8, 6)
    result = metric(
        [
            first,
            first,
            attempt("b", 2, 10, 7),
            attempt("read", 3, 4, None, kind="tool", tool_name="read_file"),
            attempt("join", 0, 10, None, kind="tool", tool_name="wait_agent_tasks"),
        ]
    )
    assert result["observed_wait_union_ms"] == 9000
    assert result["parallel_work_during_wait_ms"] == 3000
    assert result["deducted_wait_ms"] == 6000
    assert result["net_elapsed_ms"] == 14000
    assert result["unmeasured_model_attempts"] == 0


def test_timeout_with_no_output_counts_as_waiting_until_the_attempt_ends():
    result = metric(
        [
            attempt("timeout", 0, 5, None, status="failed", error={"code": "model_timeout"}),
        ]
    )
    assert result["deducted_wait_ms"] == 5000
    assert result["net_elapsed_ms"] == 15000
    assert result["timeout_wait_attempts"] == 1
    assert result["unmeasured_model_attempts"] == 0


def test_missing_first_output_on_a_successful_nonstreaming_call_is_not_invented_waiting():
    result = metric(
        [
            attempt("stream", 0, 10, 8),
            attempt("nonstream", 2, 5, None),
        ]
    )
    assert result["deducted_wait_ms"] == 5000
    assert result["net_elapsed_ms"] == 15000
    assert result["unmeasured_model_attempts"] == 1
    assert result["coverage_complete"] is False


def test_paused_time_is_not_subtracted_again_from_active_elapsed():
    result = metric(
        [attempt("model", 0, 14, 12)],
        elapsed=14000,
        events=[
            {"at": stamp(0), "status": "running"},
            {"at": stamp(2), "status": "running"},
            {"at": stamp(4), "status": "paused"},
            {"at": stamp(10), "status": "running"},
            {"at": stamp(20), "status": "succeeded"},
        ],
    )
    assert result["deducted_wait_ms"] == 6000
    assert result["net_elapsed_ms"] == 8000


def test_missing_lifecycle_events_leave_the_adjusted_duration_unavailable():
    result = metric([attempt("model", 0, 10, 8)], events=[])
    assert result["net_elapsed_ms"] is None
    assert result["deducted_wait_ms"] is None
    assert result["coverage_complete"] is False


def test_thinking_or_tool_argument_output_ends_waiting_before_the_first_text():
    observed = attempt("thinking", 0, 10, 2)
    observed["output_performance"]["first_text_ms"] = 9000
    result = metric([observed])
    assert result["deducted_wait_ms"] == 2000
    assert result["net_elapsed_ms"] == 18000


def test_clock_or_snapshot_mismatch_does_not_fabricate_zero_processing_time():
    result = metric([attempt("model", 0, 10, 8)], elapsed=2000)
    assert result["net_elapsed_ms"] is None
    assert result["coverage_complete"] is False


def test_local_failure_without_observed_output_is_unknown_instead_of_a_timeout():
    result = metric(
        [attempt("local", 0, 5, None, status="failed", error={"code": "storage_error"})]
    )
    assert result["deducted_wait_ms"] == 0
    assert result["net_elapsed_ms"] == 20000
    assert result["unmeasured_model_attempts"] == 1
