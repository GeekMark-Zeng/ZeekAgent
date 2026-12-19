"""User outcomes survive handoffs and require evidence for the actual interaction path."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    coverage_checks,
    enforce_behavior_coverage,
)
from zeekagent.modules.agent.internal.verification.verification_selection import expanded_checks


def contract(kind="navigation", viewports=None, *, persistent=False):
    intent = {
        "acceptance_outcomes": [
            {
                "requirement": "Reach product management and use its required controls.",
                "kind": kind,
                "viewports": viewports or ["narrow"],
                "persistent": persistent,
            }
        ]
    }
    definition = VerificationCheck(
        name="acceptance", stage="review", instructions="Check outcomes."
    )
    return VerificationCheck.model_validate(
        coverage_checks(
            [definition.model_dump(mode="json")],
            intent,
            ["index.html", "app.js"],
            goal=False,
        )[0]
    )


def report_for(check, calls, steps):
    outcome = check.outcome_requirements[0]
    report = VerificationReport.model_validate(
        {
            "status": "passed",
            "summary": "The required outcome was exercised.",
            "findings": [],
            "affected_paths": [],
            "dependency_paths": ["index.html", "app.js"],
            "process_ids": ["browser"],
            "acceptance_items": [
                {
                    "criterion_id": outcome.id,
                    "requirement": outcome.requirement,
                    "status": "passed",
                    "evidence": "Native navigation and controls matched the expected state.",
                    "dependency_paths": ["index.html", "app.js"],
                    "process_ids": ["browser"],
                    "scenario": {
                        "given": "A fresh entry page and two persisted products.",
                        "when": "Use the visible controls in the requested viewport.",
                        "then": "The intended view and saved values are available.",
                        "observed": "The cited assertions matched the independently chosen values.",
                        "oracle": "The public requirement promises operable product management.",
                        "assertions": [{"process_id": "browser", "browser_step": i} for i in steps],
                    },
                }
            ],
        }
    )
    return report, {
        "browser": {
            "validation_backend": "playwright_sdk",
            "browser_assertions": len(steps),
            "browser_scenario": {"entry_path": "index.html", "calls": calls},
        }
    }


def call(tool, **arguments):
    return {"tool": "browser_" + tool, "arguments": arguments}


def test_passing_report_cannot_omit_a_user_outcome_even_without_a_risk_label():
    check = contract()
    report = VerificationReport(
        status="passed",
        summary="Some checks passed.",
        findings=[],
        affected_paths=[],
        dependency_paths=["app.js"],
        process_ids=[],
    )
    checked = enforce_behavior_coverage(report, check, {})
    assert checked.status == "blocked"
    assert "product management" in checked.acceptance_items[0].requirement
    assert report.acceptance_items == []


def test_each_requested_viewport_has_a_stable_separate_outcome():
    first = contract(viewports=["desktop", "narrow"])
    second = contract(viewports=["narrow", "desktop"])
    assert len(first.outcome_requirements) == 2
    assert {r.id for r in first.outcome_requirements} == {r.id for r in second.outcome_requirements}
    assert len({r.id for r in first.outcome_requirements}) == 2


def test_reselecting_project_checks_preserves_frozen_user_outcomes():
    check = contract(viewports=["desktop", "narrow"])
    backend = SimpleNamespace(
        checks_for=lambda paths: [check.model_copy(update={"outcome_requirements": []})]
    )
    assert expanded_checks(backend, [check.model_dump(mode="json")], ["index.html"]) == [
        check.model_dump(mode="json")
    ]


@pytest.mark.parametrize(
    "prefix",
    [
        [call("click", target="#products"), call("resize", width=390, height=844)],
        [call("resize", width=1280, height=900), call("click", target="#products")],
        [call("resize", width=390, height=844), call("evaluate", function="() => openProducts()")],
    ],
)
def test_desktop_or_script_navigation_cannot_prove_a_narrow_entry_journey(prefix):
    check = contract()
    calls = prefix + [call("verify_element_visible", target="#products-view")]
    report, actions = report_for(check, calls, [len(calls) - 1])
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "blocked"
    assert checked.acceptance_items[0].status == "blocked"


def test_native_navigation_from_narrow_entry_preserves_original_evidence():
    check = contract()
    calls = [
        call("resize", width=390, height=844),
        call("reload"),
        call("click", target="#products"),
        call("verify_element_visible", target="#products-view"),
    ]
    report, actions = report_for(check, calls, [3])
    before = deepcopy(report.model_dump())
    assert enforce_behavior_coverage(report, check, actions).model_dump() == before
    assert report.model_dump() == before


def editing_calls():
    return [
        call("resize", width=390, height=844),
        call("click", target="#edit"),
        call("begin_form_edit", target="#form"),
        call("fill_form", fields=[{"target": "#stock", "value": "9"}]),
        call("click", target="#save"),
        call("verify_text_visible", text="9"),
        call("reload"),
        call("verify_form_values", target="#form", fields=[{"target": "#stock", "value": "9"}]),
    ]


@pytest.mark.parametrize(
    "missing", ["baseline", "input", "save", "reload", "after_reload_assertion"]
)
def test_persisted_edit_requires_native_edit_save_and_reload_assertions(missing):
    check = contract(kind="editing", persistent=True)
    calls = editing_calls()
    remove = {"baseline": 2, "input": 3, "save": 4, "reload": 6, "after_reload_assertion": 7}[
        missing
    ]
    calls[remove] = call("snapshot")
    steps = [5] if missing == "after_reload_assertion" else [5, 7]
    report, actions = report_for(check, calls, steps)
    assert enforce_behavior_coverage(report, check, actions).status == "blocked"


def test_persisted_native_edit_can_pass_with_the_actual_assertions():
    check = contract(kind="editing", persistent=True)
    report, actions = report_for(check, editing_calls(), [5, 7])
    assert enforce_behavior_coverage(report, check, actions).model_dump() == report.model_dump()


@pytest.mark.parametrize(
    "missing", [None, "commit", "result", "reload", "restored", "script", "unrelated"]
)
def test_transaction_proves_committed_business_state_before_and_after_reload(missing):
    check = contract(kind="transaction", persistent=True)
    calls = [
        call("resize", width=390, height=844),
        call("fill_form", fields=[{"target": "#return-quantity", "value": "2"}]),
        call("click", target="#confirm-return"),
        call("verify_text_visible", text="Refunded 2; stock 11"),
        call("reload"),
        call("verify_text_visible", text="Refunded 2; stock 11"),
    ]
    steps = [3, 5]
    if missing in {"commit", "reload"}:
        calls[2 if missing == "commit" else 4] = call("snapshot")
    elif missing in {"result", "restored"}:
        steps = [5 if missing == "result" else 3]
    elif missing == "script":
        calls[1] = call("evaluate", function="() => rewriteStock()")
    elif missing == "unrelated":
        calls[5] = call("verify_text_visible", text="Page ready")
    report, actions = report_for(check, calls, steps)
    actual = enforce_behavior_coverage(report, check, actions)
    assert actual.status == ("blocked" if missing else "passed")
    assert actual.acceptance_items[0].status == actual.status


def test_semantic_validation_cannot_relabel_one_assertion_as_invalid_and_valid_values():
    check = contract(kind="data_semantics", viewports=["desktop"])
    calls = [
        call("resize", width=1280, height=900),
        call("verify_expression", function="() => true"),
    ]
    report, actions = report_for(check, calls, [1, 1])
    assert enforce_behavior_coverage(report, check, actions).status == "blocked"


def test_semantic_validation_preserves_two_distinct_observed_assertions():
    check = contract(kind="data_semantics", viewports=["desktop"])
    calls = [
        call("resize", width=1280, height=900),
        call("verify_expression", function="() => invalidInputRejected"),
        call("verify_expression", function="() => validBoundaryAccepted"),
    ]
    report, actions = report_for(check, calls, [1, 2])
    assert enforce_behavior_coverage(report, check, actions).model_dump() == report.model_dump()


def test_unavailable_receipts_or_renamed_user_requirements_cannot_pass():
    check = contract()
    calls = [
        call("resize", width=390, height=844),
        call("click", target="#products"),
        call("verify_element_visible", target="#products-view"),
    ]
    report, actions = report_for(check, calls, [2])
    assert enforce_behavior_coverage(report, check, {}).status == "blocked"
    report.acceptance_items[0].requirement = "A different, easier requirement."
    assert enforce_behavior_coverage(report, check, actions).status == "blocked"


@pytest.mark.parametrize("screenshot_width,expected", [(1280, "blocked"), (390, "passed")])
def test_appearance_screenshot_must_share_the_asserted_viewport(screenshot_width, expected):
    check = contract(kind="appearance")
    calls = [
        call("resize", width=390, height=844),
        call("verify_element_visible", target="#products-view"),
        call("resize", width=screenshot_width, height=844),
        call("take_screenshot"),
    ]
    report, actions = report_for(check, calls, [1])
    assert enforce_behavior_coverage(report, check, actions).status == expected
