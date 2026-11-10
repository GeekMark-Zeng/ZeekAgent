"""Index observed browser assertions in the frozen scenario's call namespace."""

from typing import Any

from pydantic import JsonValue

from zeekagent.domain.browser_tools import ASSERTION_TOOLS, RecordedBrowserScenario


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
