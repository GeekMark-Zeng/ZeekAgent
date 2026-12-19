"""Check replay and conflict paths separately when users require keyed idempotency."""

import pytest

from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    enforce_behavior_coverage,
)
from zeekagent.modules.agent.internal.verification.outcome_coverage import evidence_plan

KEYED = (
    "\u91cd\u590d\u8bf7\u6c42\u5177\u6709\u5e42\u7b49\u6027\uff1b"
    "\u540c\u4e00\u952e\u7528\u4e8e\u4e0d\u540c\u5185\u5bb9\u65f6\u62d2\u7edd\u8bf7\u6c42\u3002"
)


def review(text):
    return VerificationCheck.model_validate(
        {
            "name": "acceptance",
            "stage": "review",
            "instructions": "Verify the assigned CLI.",
            "outcome_requirements": [
                {"id": "criterion:" + "a" * 64, "kind": "behavior", "requirement": text}
            ],
        }
    )


@pytest.mark.parametrize(
    ("text", "minimum"),
    [
        (KEYED, 2),
        ("Requests are idempotent. Reject different content under the same key.", 2),
        (
            "Only successful requests are idempotent. Reject different content under the same key.",
            1,
        ),
        ("Persist the selected key and reject invalid input.", 1),
        ("Render idempotently when a different tab is selected.", 1),
    ],
)
def test_planned_replays_apply_only_to_unqualified_keyed_requests(text, minimum):
    plan = evidence_plan(review(text).outcome_requirements, planning_cli=True)
    assert plan[0]["minimum_distinct_assertions"] == minimum
    if minimum > 1:
        assert "business refusal" in plan[0]["keyed_retries"]


@pytest.mark.parametrize(
    ("names", "status"),
    [
        (["accepted"], "blocked"),
        (["accepted", "accepted"], "blocked"),
        (["accepted", "unrelated"], "blocked"),
        (["accepted", "refused"], "passed"),
    ],
)
def test_successful_cli_retry_cannot_establish_behavior_after_a_business_refusal(names, status):
    check = review(KEYED)
    paths = ["main.py", "test_main.py"]
    item = {
        "criterion_id": check.outcome_requirements[0].id,
        "requirement": KEYED,
        "status": "passed",
        "evidence": "Compared CLI responses before and after a state change.",
        "dependency_paths": paths,
        "process_ids": ["p"],
        "scenario": {
            "given": "A request key and a second conflicting request.",
            "when": "Relaunch after releasing a resource and resubmit both.",
            "then": "Return the original decision and reject the conflict.",
            "observed": "The original decision persisted.",
            "oracle": "A new operation requires a new key.",
            "assertions": [
                {"process_id": "p", "test_path": paths[1], "test_name": name} for name in names
            ],
        },
    }
    report = VerificationReport.model_validate(
        {
            "status": "passed",
            "summary": "Retried requests.",
            "findings": [],
            "affected_paths": [],
            "dependency_paths": paths,
            "process_ids": ["p"],
            "acceptance_items": [item],
        }
    )
    result = enforce_behavior_coverage(
        report,
        check,
        {"p": {"tool": "run_validation", "closed_input_paths": paths}},
        command_entry="main.py",
        cli_witnesses={
            ("p", paths[1], name): ("main.py", count)
            for name, count in (("accepted", 4), ("refused", 4), ("unrelated", 1))
        },
    )
    assert result.status == status
