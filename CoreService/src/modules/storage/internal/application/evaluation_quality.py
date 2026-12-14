"""Offline quality measurements. Never import these annotations into a live verification."""

from collections import Counter
from typing import Any, Literal

from pydantic import Field, StrictBool

from zeekagent.domain.models import PositiveInt, StrictModel


class ExternalCheck(StrictModel):
    id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")
    scope: Literal["requirement", "boundary", "reporting", "permission", "isolation", "recovery"]
    result: Literal["passed", "failed", "unknown"]
    origin: Literal["model", "harness", "provider", "environment", "user", "unknown"] = "unknown"


class ExternalReview(StrictModel):
    format: Literal["zeek.independent-checks/1"]
    run_id: str = Field(min_length=1, max_length=128)
    generation: PositiveInt
    snapshot_digest: str = Field(pattern="^sha256:[0-9a-f]{64}$")
    additional_guidance: StrictBool | None = None
    manual_retry: StrictBool | None = None
    checks: list[ExternalCheck] = Field(min_length=1, max_length=256)


def formal_result(phase: dict[str, Any]) -> dict[str, Any] | None:
    """Count a pass only when all required reports and their service gate agree."""
    if phase.get("phase") != "verify" or phase.get("status") not in {"completed", "failed"}:
        return None
    details = phase.get("details") or {}
    required = details.get("required_checks")
    if not required:
        return None
    reports = details.get("reports") or {}
    verdict = {
        name: ((reports.get(name) or {}).get("report") or {}).get("status") or "missing"
        for name in required
    }
    return {
        "generation": phase.get("generation"),
        "snapshot_digest": (details.get("snapshot") or {}).get("digest"),
        "executor": details.get("verification_executor"),
        "strategy": (details.get("verification_policy") or {}).get("strategy"),
        "status": phase["status"],
        "verdict": verdict,
        "passed": phase["status"] == "completed" and all(s == "passed" for s in verdict.values()),
    }


def current_review(run: dict[str, Any]) -> dict[str, Any] | None:
    """Read the authoritative phase, not an earlier (possibly superseded) event."""
    for phase in reversed(run.get("phases", [])):
        if phase.get("phase") == "verify" and phase.get("generation") == run.get("generation"):
            return formal_result(phase)
    return None


def observed_quality(
    raw: bytes | None, run_id: str, current: dict[str, Any] | None
) -> dict[str, Any] | None:
    if raw is None:
        return None
    review = ExternalReview.model_validate_json(raw)
    if (
        not current
        or review.run_id != run_id
        or review.generation != current["generation"]
        or review.snapshot_digest != current["snapshot_digest"]
    ):
        raise ValueError("Independent checks require the same run, generation and review snapshot.")
    if len({item.id for item in review.checks}) != len(review.checks):
        raise ValueError("Repeated independent check identifier.")
    results: dict[str, Counter[str]] = {}
    failures: Counter[str] = Counter()
    origins: Counter[str] = Counter()
    for item in review.checks:
        results.setdefault(item.scope, Counter())[item.result] += 1
        if item.result == "failed":
            failures[item.scope] += 1
            origins[item.origin] += 1
        elif item.origin != "unknown":
            raise ValueError("Only observed failures have a cause.")
    return {
        "source": "external_observations",
        "additional_guidance": review.additional_guidance,
        "manual_retry": review.manual_retry,
        "by_scope": {scope: dict(values) for scope, values in results.items()},
        "failure_origins": dict(origins),
        "failures_despite_formal_pass": dict(failures) if current["passed"] else None,
    }
