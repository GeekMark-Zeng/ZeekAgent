"""Desktop actions cannot establish interaction in a subsequently resized viewport."""

import pytest

from tests.runtime.test_verification_coverage import contract, covered_report
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    enforce_behavior_coverage,
)


@pytest.mark.parametrize("goal", [False, True])
@pytest.mark.parametrize("after_resize", ["browser_evaluate", "browser_take_screenshot"])
def test_desktop_action_then_narrow_observation_cannot_prove_narrow_interaction(goal, after_resize):
    check = contract(goal=goal)
    report, actions = covered_report(check)
    calls = actions["browser"]["browser_scenario"]["calls"]
    calls[1:1] = [
        {"tool": "browser_resize", "arguments": {"width": 390, "height": 844}},
        {"tool": after_resize, "arguments": {}},
    ]
    for item in report.acceptance_items:
        item.scenario.assertions[0].browser_step += 2
    original = report.model_dump()
    checked = enforce_behavior_coverage(report, check, actions)
    required = {item.id for item in check.coverage_requirements if item.browser_required}
    assert checked.status == "blocked"
    assert {
        item.coverage_id for item in checked.acceptance_items if item.status == "blocked"
    } == required
    assert report.model_dump() == original


@pytest.mark.parametrize("after_input", ["browser_reload", "browser_navigate"])
def test_native_input_in_current_viewport_remains_evidence_after_persistence_reload(after_input):
    check = contract(goal=True)
    report, actions = covered_report(check)
    calls = actions["browser"]["browser_scenario"]["calls"]
    calls[0:0] = [{"tool": "browser_resize", "arguments": {"width": 390, "height": 844}}]
    calls[2:2] = [{"tool": after_input, "arguments": {}}]
    for item in report.acceptance_items:
        item.scenario.assertions[0].browser_step += 2
    assert enforce_behavior_coverage(report, check, actions).model_dump() == report.model_dump()


def test_input_in_a_previous_narrow_viewport_does_not_cover_another_viewport():
    check = contract()
    report, actions = covered_report(check)
    calls = actions["browser"]["browser_scenario"]["calls"]
    calls[0:0] = [{"tool": "browser_resize", "arguments": {"width": 390, "height": 844}}]
    calls[2:2] = [{"tool": "browser_resize", "arguments": {"width": 320, "height": 720}}]
    for item in report.acceptance_items:
        item.scenario.assertions[0].browser_step += 2
    checked = enforce_behavior_coverage(report, check, actions)
    assert checked.status == "blocked"
    outcome = next(i for i in checked.acceptance_items if i.coverage_id == "accepted_transition")
    assert outcome.status == "blocked"
