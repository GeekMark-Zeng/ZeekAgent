"""The read-only exporter distinguishes published reviews from independent product checks."""

import json

import pytest

from zeekagent.adapters.storage.internal.application.evaluation_metrics import evaluate_run

DIGEST = "sha256:" + "a" * 64


def phase(result="passed", *, status="completed", generation=1):
    return {
        "phase": "verify",
        "status": status,
        "generation": generation,
        "details": {
            "required_checks": ["acceptance"],
            "reports": {"acceptance": {"report": {"status": result}}},
            "snapshot": {"digest": DIGEST},
            "verification_executor": "independent",
            "verification_policy": {"strategy": "standard"},
        },
    }


def evaluate(*events, current=None, generation=1, **kwargs):
    run = {
        "id": "run",
        "status": "succeeded",
        "harness_mode": "sim",
        "generation": generation,
        "phases": list(events) if current is None else current,
    }
    return evaluate_run(run, [], {}, [], list(events), [], **kwargs)


def test_failed_review_gate_cannot_count_as_a_pass_even_if_every_report_claims_success():
    result = evaluate(phase(status="failed"))
    assert result["first_formal_verdict"] == {"acceptance": "passed"}
    assert result["first_formal_pass"] is False
    assert result["current_formal"]["passed"] is False


def checks(*items, **changes):
    return json.dumps(
        {
            "format": "zeek.independent-checks/1",
            "run_id": "run",
            "generation": 1,
            "snapshot_digest": DIGEST,
            "checks": list(items),
            **changes,
        }
    ).encode()


def test_the_current_snapshot_does_not_replace_a_failed_first_review():
    result = evaluate(phase("blocked", status="failed"), phase(), current=[phase()])
    assert result["first_formal_pass"] is False
    assert result["harness_mode"] == "sim"
    assert result["current_formal"] == {
        "passed": True,
        "verdict": {"acceptance": "passed"},
        "executor": "independent",
        "strategy": "standard",
        "status": "completed",
        "snapshot_digest": DIGEST,
        "generation": 1,
    }
    assert result["independent_checks"] is None


@pytest.mark.parametrize("latest", [[], [phase(status="running", generation=2)], [phase()]])
def test_missing_or_superseded_current_evidence_never_reuses_old_success(latest):
    result = evaluate(phase(), current=latest, generation=2)
    assert result["first_formal_pass"] is True
    assert result["current_formal"] is None


def test_independent_aggregate_failures_remain_visible_alongside_the_original_pass():
    raw = checks(
        {"id": "typical", "scope": "requirement", "result": "passed"},
        {"id": "finite_sum", "scope": "boundary", "result": "failed"},
        {"id": "crash_replay", "scope": "recovery", "result": "unknown"},
        {"id": "omission", "scope": "reporting", "result": "failed", "origin": "harness"},
        manual_retry=False,
    )
    result = evaluate(phase(), independent_checks=raw)
    assert result["current_formal"]["passed"] is True
    assert result["independent_checks"] == {
        "source": "external_observations",
        "additional_guidance": None,
        "manual_retry": False,
        "by_scope": {
            "requirement": {"passed": 1},
            "boundary": {"failed": 1},
            "reporting": {"failed": 1},
            "recovery": {"unknown": 1},
        },
        "failure_origins": {"unknown": 1, "harness": 1},
        "failures_despite_formal_pass": {"boundary": 1, "reporting": 1},
    }


def test_successful_independent_examples_cannot_greenlight_a_blocked_review():
    raw = checks({"id": "typical", "scope": "requirement", "result": "passed"})
    result = evaluate(phase("blocked", status="failed"), independent_checks=raw)
    assert result["current_formal"]["passed"] is False
    assert result["independent_checks"]["failures_despite_formal_pass"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"run_id": "other"},
        {"generation": 2},
        {"snapshot_digest": "sha256:" + "b" * 64},
        {"format": "future"},
        {"additional_guidance": "false"},
        {"prompt": "not accepted"},
    ],
)
def test_observations_must_match_one_immutable_review(change):
    raw = checks({"id": "edge", "scope": "requirement", "result": "passed"}, **change)
    with pytest.raises(ValueError):
        evaluate(phase(), independent_checks=raw)


def test_duplicate_observations_cannot_inflate_coverage():
    item = {"id": "edge", "scope": "requirement", "result": "passed"}
    with pytest.raises(ValueError, match="Repeated"):
        evaluate(phase(), independent_checks=checks(item, item))


def test_no_cause_is_inferred_for_an_unobserved_boundary():
    raw = checks({"id": "large", "scope": "boundary", "result": "unknown", "origin": "model"})
    with pytest.raises(ValueError, match="cause"):
        evaluate(phase(), independent_checks=raw)
