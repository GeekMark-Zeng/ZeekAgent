"""Metrics preserve overlap, missing usage and the original formal verdict."""

from zeekagent.adapters.storage.internal.application.evaluation_metrics import evaluate_run


def test_metrics_deduplicate_attempts_union_overlap_and_preserve_unknown_usage():
    attempts = [
        {
            "id": "a",
            "kind": "model",
            "status": "succeeded",
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:03Z",
        },
        {
            "id": "b",
            "kind": "model",
            "status": "failed",
            "created_at": "2026-01-01T00:00:02Z",
            "updated_at": "2026-01-01T00:00:04Z",
        },
    ]
    phases = [
        {
            "phase": "verify",
            "status": "completed",
            "details": {
                "required_checks": ["acceptance"],
                "reports": {"acceptance": {"report": {"status": status}}},
            },
        }
        for status in ["blocked", "passed"]
    ]
    result = evaluate_run(
        {"id": "run", "status": "succeeded"},
        [*attempts, attempts[0]],
        {"a": {"total_tokens": 120}},
        [{"id": "p", "status": "exited", "exit_code": 1, "termination_reason": "completed"}],
        phases,
        [{"id": "s", "kind": "steer"}],
    )
    assert result["model_attempts"] == {"succeeded": 1, "failed": 1}
    assert result["model_interval_union_ms"] == 4000
    assert result["tokens"]["total_tokens"] == {
        "known_sum": 120,
        "unknown_attempts": 1,
        "complete": False,
    }
    assert result["first_formal_pass"] is False
    assert result["processes"] == {"count": 1, "passed": 0, "not_passed": 1}
    assert result["steer_inputs"] == 1


def test_absent_formal_verification_is_unknown_instead_of_a_pass():
    result = evaluate_run({"id": "run", "status": "succeeded"}, [], {}, [], [], [])
    assert result["first_formal_pass"] is None


def test_malformed_calls_are_counted_without_inventing_executed_tool_attempts():
    rejected = {
        "invocation_id": "parent",
        "attempt_id": "model-1",
        "tool_call_id": "provider-call",
        "tool_name": "run_browser",
    }
    result = evaluate_run(
        {"id": "run", "status": "succeeded"},
        [{"id": "executed", "kind": "tool", "status": "succeeded"}],
        {},
        [],
        [],
        [],
        argument_rejections=[rejected, rejected, {**rejected, "invocation_id": "child"}],
    )
    assert result["tool_attempts"] == {"succeeded": 1}
    assert result["tool_argument_rejections"] == {
        "observed": True,
        "count": 2,
        "by_tool": {"run_browser": 2},
    }


def test_missing_argument_rejection_observations_are_not_reported_as_zero():
    result = evaluate_run({"id": "run", "status": "succeeded"}, [], {}, [], [], [])
    assert result["tool_argument_rejections"] == {"observed": False, "count": None, "by_tool": {}}
