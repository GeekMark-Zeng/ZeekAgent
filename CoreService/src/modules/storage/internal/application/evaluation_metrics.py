"""Summarize observed run evidence without treating missing usage or checks as success."""

from collections import Counter
from datetime import datetime
from typing import Any

from zeekagent.modules.storage.internal.application.evaluation_wait_time import adjusted_time
from zeekagent.modules.storage.internal.application.phase_timings import covered
from zeekagent.modules.storage.internal.application.request_metrics import DETAILS


def evaluate_run(
    run: dict[str, Any],
    attempts: list[dict[str, Any]],
    usage: dict[str, dict[str, Any]],
    processes: list[dict[str, Any]],
    phases: list[dict[str, Any]],
    inputs: list[dict[str, Any]],
    *,
    run_events: list[dict[str, Any]] | None = None,
    argument_rejections: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    unique = {item["id"]: item for item in attempts}
    models = [item for item in unique.values() if item["kind"] == "model"]
    tools = [item for item in unique.values() if item["kind"] == "tool"]
    rejected = {
        (item["invocation_id"], item["attempt_id"], item["tool_call_id"]): item
        for item in argument_rejections or []
    }
    totals = {}
    for field in DETAILS:
        values = [usage.get(item["id"], {}).get(field) for item in models]
        totals[field] = {
            "known_sum": sum(value for value in values if isinstance(value, int)),
            "unknown_attempts": sum(value is None for value in values),
            "complete": all(value is not None for value in values),
        }
    intervals = [
        (
            datetime.fromisoformat(item["created_at"]).timestamp() * 1000,
            datetime.fromisoformat(item["updated_at"]).timestamp() * 1000,
        )
        for item in models
        if item["status"] != "running"
    ]
    verdict = None
    for phase in phases:
        details = phase.get("details", {})
        required = details.get("required_checks", [])
        reports = details.get("reports", {})
        if (
            phase.get("phase") == "verify"
            and phase.get("status") in {"completed", "failed"}
            and required
        ):
            verdict = {
                name: reports.get(name, {}).get("report", {}).get("status", "missing")
                for name in required
            }
            break
    commands = {item["id"]: item for item in processes}
    passed = sum(
        item.get("status") == "exited"
        and item.get("exit_code") == 0
        and item.get("termination_reason") == "completed"
        for item in commands.values()
    )
    return {
        "format": "zeek.evaluation/1",
        "run_id": run["id"],
        "status": run["status"],
        "active_elapsed_ms": run.get("elapsed_ms"),
        "time_excluding_model_wait": adjusted_time(run, list(unique.values()), run_events or []),
        "model_attempts": dict(Counter(item["status"] for item in models)),
        "tool_attempts": dict(Counter(item["status"] for item in tools)),
        "tool_argument_rejections": {
            "observed": argument_rejections is not None,
            "count": len(rejected) if argument_rejections is not None else None,
            "by_tool": dict(Counter(item["tool_name"] for item in rejected.values())),
        },
        "model_interval_union_ms": round(covered(intervals)),
        "tokens": totals,
        "processes": {
            "count": len(commands),
            "passed": passed,
            "not_passed": len(commands) - passed,
        },
        "first_formal_verdict": verdict,
        "first_formal_pass": all(value == "passed" for value in verdict.values())
        if verdict
        else None,
        "steer_inputs": len({item["id"] for item in inputs if item.get("kind") == "steer"}),
        "phase_timings": [
            {
                "phase": item["phase"],
                "iteration": item.get("iteration", 0),
                "generation": item.get("generation"),
                "timing": item.get("details", {}).get("timing"),
            }
            for item in run.get("phases", [])
        ],
        "notice": "One run including child attempts. Token totals are known subtotals, "
        "not billing. "
        "Malformed argument rejections are separate from tool attempts because they executed "
        "no tool; their count includes only retained native rejection records. "
        "Parallel model intervals are unioned. First formal pass is not a product-quality score; "
        "external acceptance and interventions must be recorded separately.",
    }
