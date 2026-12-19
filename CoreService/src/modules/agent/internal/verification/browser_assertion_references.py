"""Index observed browser assertions in the frozen scenario's call namespace."""

from typing import Any

from pydantic import JsonValue

from zeekagent.domain.browser_tools import ASSERTION_TOOLS, RecordedBrowserScenario
from zeekagent.domain.browser_touch import confirmed_taps
from zeekagent.modules.agent.internal.runtime.browser_interactions import (
    reload_pairs,
    touch_outcomes,
)

# The compact verifier catalog and live preview must point to the same result indices.
ASSERTION_INDICES = ("assertion_viewports", "touch_assertions", "reload_pairs")


def browser_assertion_references(
    process_id: str, scenario_value: Any, report: Any
) -> list[JsonValue]:
    try:
        scenario = RecordedBrowserScenario.model_validate(scenario_value)
    except ValueError:
        return []
    steps = report.get("steps") if isinstance(report, dict) else None
    if (
        not isinstance(steps, list)
        or not steps
        or not isinstance(steps[0], dict)
        or steps[0].get("tool") != "browser_navigate"
        or steps[0].get("status") != "success"
        or len(steps) > len(scenario.calls) + 1
    ):
        return []
    references: list[JsonValue] = []
    for index, step in enumerate(steps[1:]):
        call = scenario.calls[index]
        if (
            not isinstance(step, dict)
            or step.get("tool") != call.tool
            or step.get("status") not in {"success", "error"}
            or step.get("status") == "error"
            and index != len(steps) - 2
        ):
            return []
        if call.tool in ASSERTION_TOOLS:
            references.append(
                {
                    "reference": {"process_id": process_id, "browser_step": index},
                    "requirement": call.requirement,
                    "status": step["status"],
                }
            )
    return references


def browser_assertion_receipt(
    process_id: str, scenario_value: Any, report: Any, *, completed: bool
) -> dict[str, JsonValue]:
    """Group observed assertion indices by explicit resize without changing citation identity."""
    references = browser_assertion_references(process_id, scenario_value, report)
    result: dict[str, JsonValue] = {"assertion_references": references}
    if not completed or not references or not isinstance(scenario_value, dict):
        return result
    # Both producers pass the stored JSON action. The index already checked the tool
    # sequence, including the implicit navigation. Partial reports are diagnostic only.
    calls = scenario_value["calls"]
    steps = report["steps"]
    if len(steps) != len(calls) + 1 or steps[-1]["status"] != "success":
        return result
    groups: dict[str, list[JsonValue]] = {}
    observed: set[int] = set()
    has_touch = False
    has_reload = False
    viewport = "no_browser_resize"
    for index, call in enumerate(calls):
        if call["tool"] == "browser_resize":
            width = call.get("arguments", {}).get("width")
            viewport = f"{width}px" if type(width) is int and width > 0 else "unknown_width"
        elif call["tool"] == "browser_tap":
            has_touch = True
        elif call["tool"] == "browser_reload":
            has_reload = True
        elif call["tool"] in ASSERTION_TOOLS:
            groups.setdefault(viewport, []).append(index)
            observed.add(index)
    result["assertion_viewports"] = {key: value for key, value in groups.items()}
    if has_touch:
        taps = confirmed_taps(scenario_value, report)
        if not taps:
            return {"assertion_references": []}
        result["touch_steps"] = [i for i in sorted(taps)]
        result["touch_assertions"] = [i for i in sorted(touch_outcomes(calls, observed, taps))]
    if has_reload:
        # Never offer an unscoped pair as evidence of a requested viewport.
        scoped = observed.difference(
            groups.get("no_browser_resize", []), groups.get("unknown_width", [])
        )
        pairs = reload_pairs(calls, scoped)
        if pairs:
            result["reload_pairs"] = [[before, after] for before, after in pairs]
    return result
