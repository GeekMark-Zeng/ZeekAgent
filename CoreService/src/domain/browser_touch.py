"""A paired host's trusted, single-contact event sequence is distinct from an assertion."""

from typing import Any

from zeekagent.domain.browser_tools import ASSERTION_TOOLS, BrowserCall, BrowserScenario

TOUCH_EVENTS = ("pointerdown", "touchstart", "pointerup", "touchend")


def observed_tap(calls: list[BrowserCall], index: int, value: Any) -> bool:
    if not isinstance(value, dict) or not 0 <= index < len(calls):
        return False
    call = calls[index]
    if (
        call.tool != "browser_tap"
        or not isinstance(value.get("target"), str)
        or not value["target"].strip()
        or value["target"] != call.arguments.get("target")
        or type(value.get("browser_step")) is not int
        or value["browser_step"] != index
        or value.get("is_trusted") is not True
        or value.get("pointer_type") != "touch"
        or type(value.get("contacts")) is not int
        or value["contacts"] != 1
        or value.get("events") != list(TOUCH_EVENTS)
    ):
        return False
    last_resize = next(
        (c.arguments for c in reversed(calls[:index]) if c.tool == "browser_resize"), None
    )
    for key in ("width", "height"):
        observed = value.get(f"viewport_{key}")
        if type(observed) is not int or not 0 < observed <= 8192:
            return False
        if last_resize is not None and (
            type(last_resize.get(key)) is not int or observed != last_resize[key]
        ):
            return False
    return True


def confirmed_taps(scenario_value: Any, report: Any) -> frozenset[int]:
    """Only complete, successful and uninterrupted paired runs can supply touch witnesses."""
    try:
        scenario = BrowserScenario.model_validate(scenario_value)
    except ValueError:
        return frozenset()
    if scenario.engine != "chromium" or not isinstance(report, dict):
        return frozenset()
    security = report.get("security")
    steps = report.get("steps")
    if (
        report.get("backend") != "playwright_sdk"
        or report.get("engine") != "chromium"
        or report.get("runtime") != "electron"
        or report.get("security_profile") != "electron_sandboxed_snapshot_v1"
        or not isinstance(security, dict)
        or security.get("manual_intervention") is not False
        or not all(
            security.get(key) is True
            for key in ("renderer_sandbox", "isolated_session", "node_integration_disabled")
        )
        or report.get("error") != ""
        or not isinstance(steps, list)
        or len(steps) != len(scenario.calls) + 1
        or type(report.get("completed_calls")) is not int
        or report.get("completed_calls") != len(steps)
        or type(report.get("assertions")) is not int
        or report.get("assertions") != sum(c.tool in ASSERTION_TOOLS for c in scenario.calls)
    ):
        return frozenset()
    taps = set()
    for offset, step in enumerate(steps):
        index = offset - 1
        tool = scenario.calls[index].tool if offset else "browser_navigate"
        if (
            not isinstance(step, dict)
            or step.get("tool") != tool
            or step.get("status") != "success"
        ):
            return frozenset()
        if tool == "browser_tap":
            if not observed_tap(scenario.calls, index, step.get("touch")):
                return frozenset()
            taps.add(index)
        elif "touch" in step:
            return frozenset()
    return frozenset(taps)
