"""Strict paired comparison with unknown usage preserved as unknown."""

from typing import Any

from zeekagent.evaluation import SUITE_VERSION
from zeekagent.evaluation.suites.cases import CASES


def indexed(report: dict[str, Any]) -> dict[tuple[str, int], dict[str, Any]]:
    if report.get("suite") != SUITE_VERSION:
        raise ValueError("Unsupported evaluation suite")
    cases, repeats = report["cases"], report["repeats"]
    if (
        type(repeats) is not int
        or not 1 <= repeats <= 20
        or not isinstance(cases, list)
        or not cases
        or any(not isinstance(name, str) or name not in CASES for name in cases)
        or len(cases) != len(set(cases))
    ):
        raise ValueError("Report must contain distinct known cases and 1..20 repeats")
    for item in report["results"]:
        if type(item.get("passed")) is not bool or (
            item["passed"] and item.get("status") != "succeeded"
        ):
            raise ValueError("Only a succeeded trial with a boolean grade may pass")
    expected = {(name, repeat) for name in cases for repeat in range(1, repeats + 1)}
    result = {(item["case"], item["repeat"]): item for item in report["results"]}
    if len(result) != len(report["results"]) or set(result) != expected:
        raise ValueError("Report contains missing, duplicate or unexpected trials")
    return result


def compare(baseline: dict[str, Any], enhanced: dict[str, Any]) -> dict[str, Any]:
    before, after = indexed(baseline), indexed(enhanced)
    if before.keys() != after.keys():
        raise ValueError("Reports must cover the same cases and repeat count")
    warnings = ["Model/configuration equivalence is user-declared, not independently verified."]
    for field in ("model_ref", "conditions", "evaluation_mode"):
        if baseline.get(field) != enhanced.get(field):
            raise ValueError(f"Different evaluation conditions: {field}")
    rows = []
    for key in sorted(before):
        left, right = before[key], after[key]
        for field in ("observed_models",):
            if left.get(field) != right.get(field):
                warnings.append(f"{key}: different or unavailable {field}")
        for field in (
            "model_ref",
            "reasoning_effort",
            "context_window_tokens",
            "max_output_tokens",
        ):
            if left.get("context", {}).get(field) != right.get("context", {}).get(field):
                warnings.append(f"{key}: different observed {field}")
        row: dict[str, Any] = {
            "case": key[0],
            "repeat": key[1],
            "baseline_passed": left["passed"],
            "enhanced_passed": right["passed"],
            "baseline_status": left["status"],
            "enhanced_status": right["status"],
        }
        for name in ("total_tokens", "input_tokens", "output_tokens"):
            a, b = (left.get("usage") or {}).get(name), (right.get("usage") or {}).get(name)
            row[name + "_delta"] = b - a if a is not None and b is not None else None
        row["elapsed_seconds_delta"] = right["elapsed_seconds"] - left["elapsed_seconds"]
        rows.append(row)
    return {
        "suite": SUITE_VERSION,
        "trials": len(rows),
        "baseline_passed": sum(bool(item["passed"]) for item in before.values()),
        "enhanced_passed": sum(bool(item["passed"]) for item in after.values()),
        "warnings": warnings,
        "rows": rows,
        "interpretation": "Small diagnostic suite; not a general benchmark or proof of uplift.",
    }
