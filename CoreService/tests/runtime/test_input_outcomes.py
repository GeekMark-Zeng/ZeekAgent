"""Citations must bind the required input and the saved state within one viewport."""

import pytest

from tests.runtime.test_user_outcome_coverage import call, contract, report_for
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    enforce_behavior_coverage,
)


def verify(**state):
    return call("verify_expression", function="() => readVisibleGameState()", expected=state)


def required(text, *, persistent=False, viewport="desktop"):
    check = contract(kind="behavior", viewports=[viewport], persistent=persistent)
    outcome = check.outcome_requirements[0].model_copy(update={"requirement": text})
    return check.model_copy(update={"outcome_requirements": [outcome]})


@pytest.mark.parametrize("action", ["click", "mouse_click_xy", "press_key", "evaluate", "tap"])
def test_requested_touch_cannot_pass_with_a_mouse_script_or_unconfirmed_tap(action):
    check = required("Operate the game using touchscreen controls.")
    calls = [call("resize", width=1280, height=800), call(action), verify(column=2)]
    report, actions = report_for(check, calls, [2])
    actual = enforce_behavior_coverage(report, check, actions)
    assert actual.status == "blocked"
    assert "browser_tap" in actual.acceptance_items[0].evidence


@pytest.mark.parametrize("missing", ["before", "after", "input", "reload", "different", "resize"])
def test_progress_requires_a_cited_same_state_pair_around_reload(missing):
    check = required("Keep saved progress after a reload.", persistent=True)
    calls = [
        call("resize", width=1280, height=800),
        call("press_key", key="ArrowRight"),
        verify(column=2, moves=1),
        call("reload"),
        verify(column=2, moves=1),
    ]
    indices = [2, 4]
    if missing == "before":
        indices = [4]
    elif missing == "after":
        indices = [2]
    elif missing == "input":
        calls[1] = call("evaluate", function="() => fakeMove()")
    elif missing == "reload":
        calls[3] = call("snapshot")
    elif missing == "different":
        calls[4] = verify(column=1, moves=0)
    else:
        calls.insert(4, call("resize", width=1280, height=800))
        indices[1] += 1
    report, actions = report_for(check, calls, indices)
    actual = enforce_behavior_coverage(report, check, actions)
    assert actual.status == "blocked"
    assert "reload" in actual.acceptance_items[0].evidence


def test_unscoped_recovery_points_to_the_missing_resize_instead_of_an_unrelated_edit():
    check = required("Recover the saved game.", persistent=True)
    calls = [
        call("press_key", key="ArrowRight"),
        verify(column=2),
        call("reload"),
        verify(column=2),
    ]
    report, actions = report_for(check, calls, [1, 3])
    actual = enforce_behavior_coverage(report, check, actions)
    assert actual.status == "blocked"
    assert "browser_resize" in actual.acceptance_items[0].evidence
    assert "768" in actual.acceptance_items[0].evidence


@pytest.mark.parametrize("viewport,width", [("desktop", 768), ("narrow", 480)])
def test_both_cited_states_in_one_scoped_journey_are_accepted(viewport, width):
    check = required("Keep saved progress.", persistent=True, viewport=viewport)
    calls = [
        call("resize", width=width, height=800),
        call("press_key", key="ArrowRight"),
        verify(column=2),
        call("reload"),
        verify(column=2),
    ]
    report, actions = report_for(check, calls, [2, 4])
    assert enforce_behavior_coverage(report, check, actions) == report


@pytest.mark.parametrize("fault", ["click", "new_width", "reload", "script", "old", "uncited"])
def test_verified_input_cannot_be_assigned_to_an_unrelated_assertion(fault):
    check = required("\u53ef\u4f7f\u7528\u89e6\u5c4f\u64cd\u4f5c\u6e38\u620f\u3002")
    resize = call("resize", width=1280, height=800)
    calls = [
        resize,
        call("verify_text_visible", text="Start"),
        call("tap", target="#start"),
        {
            "click": call("click", target="#start"),
            "new_width": resize,
            "reload": call("reload"),
            "script": call("evaluate", function="() => doSomethingElse()"),
            "old": call("snapshot"),
            "uncited": call("snapshot"),
        }[fault],
        call("verify_text_visible", text="Playing"),
    ]
    report, actions = report_for(check, calls, [1 if fault == "uncited" else 4])
    actions["browser"]["verified_taps"] = frozenset([1 if fault == "old" else 2])
    assert enforce_behavior_coverage(report, check, actions).status == "blocked"


def test_scoped_mouse_behavior_does_not_fill_a_missing_touch_or_reload_obligation():
    from tests.runtime.test_browser_readiness import recorded
    from zeekagent.modules.agent.internal.verification.evidence_readiness import readiness_gaps

    rows, actions = recorded(
        [("resize", {"width": 1280}), ("click", {}), ("verify_text_visible", {"text": "Saved"})]
    )
    outcomes = [
        {"kind": kind, "viewports": ["desktop"], "persistent": persistent, "requirement": text}
        for kind, persistent, text in [
            ("behavior", False, "Operate using the mouse."),
            ("behavior", True, "Restore after reload."),
            ("touch", False, "Play by touch."),
        ]
    ]
    gaps = readiness_gaps(
        "Verify the experience.",
        ["app.js"],
        {},
        rows,
        actions,
        {},
        intent={"acceptance_outcomes": outcomes},
    )
    assert set(gaps) == {"desktop_touch", "desktop_behavior"}
    assert "browser_reload" in gaps["desktop_behavior"]
    assert "browser_tap" in gaps["desktop_touch"]


def test_mobile_layout_does_not_implicitly_require_a_touch_input():
    check = required("A mobile phone layout.", viewport="narrow")
    calls = [call("resize", width=390), call("verify_element_visible", target="#nav")]
    report, actions = report_for(check, calls, [1])
    assert enforce_behavior_coverage(report, check, actions) == report


@pytest.mark.parametrize("complete", [True, False])
def test_readiness_uses_the_owned_touch_receipt_for_an_unscoped_typed_request(complete):
    from tests.runtime.test_browser_readiness import recorded
    from zeekagent.modules.agent.internal.verification.evidence_readiness import readiness_gaps

    rows, actions = recorded(
        [("tap", {"target": "#start"}), ("verify_text_visible", {"text": "Running"})]
    )
    if complete:
        rows["browser-0"]["touch_steps"] = [0]
    else:
        actions["browser-0"]["verified_taps"] = [0]
    intent = {
        "acceptance_outcomes": [
            {"kind": "touch", "requirement": "Play a game.", "viewports": [], "persistent": False}
        ]
    }
    gaps = readiness_gaps("Play a game.", ["app.js"], {}, rows, actions, {}, intent=intent)
    assert set(gaps) == (set() if complete else {"any_touch"})


@pytest.mark.parametrize(
    "text",
    [
        "Use the keyboard without touch input.",
        "Check the CLI supports touch commands on an empty file.",
        "\u952e\u76d8\u64cd\u4f5c\uff0c\u65e0\u9700\u89e6\u5c4f\u3002",
    ],
)
def test_legacy_behavior_does_not_invent_a_touch_requirement(text):
    check = required(text)
    calls = [
        call("resize", width=1280),
        call("press_key", key="Enter"),
        call("verify_text_visible", text="Playing"),
    ]
    report, actions = report_for(check, calls, [2])
    assert enforce_behavior_coverage(report, check, actions) == report


def test_a_script_before_a_native_assertion_cannot_supply_the_result_of_touch():
    check = contract(kind="touch")
    calls = [
        call("resize", width=390),
        call("tap", target="#start"),
        call(
            "verify_expression", function="() => {document.body.innerText = 'Playing'; return true}"
        ),
        call("verify_text_visible", text="Playing"),
    ]
    report, actions = report_for(check, calls, [3])
    actions["browser"]["verified_taps"] = frozenset({1})
    assert enforce_behavior_coverage(report, check, actions).status == "blocked"


def test_a_typed_persistent_touch_needs_the_activated_result_on_both_sides_of_reload():
    check = contract(kind="touch", persistent=True)
    observed = call("verify_text_visible", text="Playing")
    calls = [
        call("resize", width=390),
        call("tap", target="#start"),
        observed,
        call("reload"),
        observed,
    ]
    report, actions = report_for(check, calls, [2, 4])
    actions["browser"]["verified_taps"] = frozenset({1})
    assert enforce_behavior_coverage(report, check, actions) == report
