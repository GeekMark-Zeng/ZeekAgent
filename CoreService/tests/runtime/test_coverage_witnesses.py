"""Shared supporting evidence must not consume every distinct coverage witness."""

import pytest

from tests.runtime.test_verification_coverage import contract, covered_report
from zeekagent.domain.verification_coverage import AssertionReference
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    enforce_behavior_coverage,
)


def references(*steps):
    return [AssertionReference(process_id="browser", browser_step=step) for step in steps]


@pytest.mark.parametrize("goal", [False, True])
def test_shared_support_keeps_each_obligations_distinct_executed_witness(goal):
    check = contract(goal=goal)
    report, actions = covered_report(check)
    calls = actions["browser"]["browser_scenario"]["calls"]
    common = len(calls)
    calls.append({"tool": "browser_verify_expression", "arguments": {"function": "() => true"}})
    for item in report.acceptance_items:
        item.scenario.assertions.extend(references(common))
    original = report.model_dump()
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "passed"
    assert checked.model_dump() == original
    assert report.model_dump() == original


def test_witness_assignment_reconsiders_an_earlier_choice_instead_of_rejecting_valid_coverage():
    check = contract()
    report, actions = covered_report(check)
    report.acceptance_items[0].scenario.assertions = references(1, 2)
    report.acceptance_items[1].scenario.assertions = references(1)
    original = report.model_dump()
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "passed"
    assert checked.model_dump() == original


def test_repeating_a_named_test_in_a_second_process_is_not_an_independent_obligation():
    check = contract(rendered=False)
    check.coverage_requirements = check.coverage_requirements[:2]
    report, _ = covered_report(check)
    body = report.model_dump(mode="json")
    body.update(process_ids=["early", "later"], dependency_paths=["test_room.py"])
    actions = {}
    for item, pid in zip(body["acceptance_items"], body["process_ids"], strict=True):
        item.update(process_ids=[pid], dependency_paths=["test_room.py"])
        item["scenario"]["assertions"] = [
            {"process_id": pid, "test_path": "test_room.py", "test_name": "test_room.Room.test_id"}
        ]
        actions[pid] = {
            "tool": "run_validation",
            "argv": ["python", "-m", "unittest", "-v"],
            "execution_scope": "readonly_snapshot",
            "closed_input_paths": ["test_room.py"],
        }
    checked = enforce_behavior_coverage(type(report).model_validate(body), check, actions)
    assert [item.status for item in checked.acceptance_items] == ["passed", "blocked"]
    assert "already covers" in checked.acceptance_items[1].evidence


def test_two_distinct_assertions_cannot_prove_three_separate_obligations():
    check = contract()
    report, actions = covered_report(check)
    for item in report.acceptance_items[:3]:
        item.scenario.assertions = references(1, 2, 1)
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "blocked"
    assert [item.coverage_id for item in checked.acceptance_items if item.status == "blocked"] == [
        "relationship_integrity"
    ]


@pytest.mark.parametrize("invalid", ["unknown_process", "observation", "outside_calls"])
def test_one_valid_witness_does_not_hide_an_invalid_supporting_reference(invalid):
    check = contract()
    report, actions = covered_report(check)
    item = report.acceptance_items[0]
    extra = AssertionReference(
        process_id="unknown" if invalid == "unknown_process" else "browser",
        browser_step=99 if invalid == "outside_calls" else 0,
    )
    if invalid == "unknown_process":
        item.process_ids.append("unknown")
        report.process_ids.append("unknown")
    item.scenario.assertions.append(extra)
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "blocked"
    assert checked.acceptance_items[0].status == "blocked"
