"""Two frozen viewport outcomes may independently support one coverage obligation."""

import pytest

from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    enforce_behavior_coverage,
)
from zeekagent.modules.agent.internal.verification.outcome_coverage import outcome_requirements


def fixture():
    reqs = outcome_requirements(
        {
            "acceptance_outcomes": [
                {
                    "requirement": "Filter sales and refunds by date.",
                    "kind": "behavior",
                    "viewports": ["desktop", "narrow"],
                    "persistent": False,
                }
            ]
        }
    )
    check = VerificationCheck.model_validate(
        {
            "name": "acceptance",
            "stage": "review",
            "instructions": "Check the real date controls.",
            "outcome_requirements": reqs,
            "coverage_requirements": [
                {
                    "id": "accepted_transition",
                    "requirement": "Select a date and verify the matching orders.",
                    "browser_required": True,
                }
            ],
        }
    )
    items = []
    actions = {}
    for req in reqs:
        pid = req.viewport
        items.append(
            {
                "criterion_id": req.id,
                "requirement": req.requirement,
                "coverage_id": "accepted_transition",
                "status": "passed",
                "evidence": "The fixture's single matching order was shown.",
                "dependency_paths": ["app.js"],
                "process_ids": [pid],
                "scenario": {
                    "given": "Two orders dated one day apart.",
                    "when": "Filter by today.",
                    "then": "Only the newer order appears.",
                    "observed": "One matching order.",
                    "oracle": "Only the second fixture was entered today.",
                    "assertions": [{"process_id": pid, "browser_step": 2}],
                },
            }
        )
        actions[pid] = {
            "validation_backend": "playwright_sdk",
            "browser_assertions": 1,
            "browser_scenario": {
                "calls": [
                    {
                        "tool": "browser_resize",
                        "arguments": {"width": 1280 if pid == "desktop" else 390},
                    },
                    {"tool": "browser_click", "arguments": {"target": "#today"}},
                    {
                        "tool": "browser_verify_expression",
                        "arguments": {"function": "() => orders.length === 1"},
                    },
                ]
            },
        }
    report = VerificationReport.model_validate(
        {
            "status": "passed",
            "summary": "Both requested viewports passed.",
            "findings": [],
            "affected_paths": [],
            "dependency_paths": ["app.js"],
            "process_ids": list(actions),
            "acceptance_items": items,
        }
    )
    return check, report, actions


def test_distinct_frozen_viewport_witnesses_can_support_the_same_coverage_label():
    check, report, actions = fixture()
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "passed"
    assert checked.acceptance_items == report.acceptance_items


def test_missing_narrow_witness_is_not_filled_in_by_the_desktop_result():
    check, report, actions = fixture()
    actions["narrow"]["browser_scenario"]["calls"][0]["arguments"]["width"] = 1280
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "blocked"
    assert [item.status for item in checked.acceptance_items] == ["passed", "blocked"]


@pytest.mark.parametrize("bad", ["unbound", "same_id", "unrelated"])
def test_shared_coverage_still_rejects_ambiguous_or_unrelated_claims(bad):
    check, report, actions = fixture()
    if bad == "unbound":
        report.acceptance_items[1].criterion_id = None
    elif bad == "same_id":
        report.acceptance_items[1].criterion_id = report.acceptance_items[0].criterion_id
    else:
        check.outcome_requirements[
            1
        ].requirement = "Display the cash balance in a different report."
        report.acceptance_items[1].requirement = check.outcome_requirements[1].requirement
    assert enforce_behavior_coverage(report, check, actions).status == "blocked"
