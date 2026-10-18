"""Complete report-format examples without fabricated successful execution evidence."""

from typing import Any

REPORT_EXAMPLES: dict[str, dict[str, Any]] = {
    "DeliveryReport": {
        "status": "blocked",
        "summary": "The required input contract is unavailable; implementation is incomplete.",
        "criteria": [{"criterion_id": "criterion-1", "status": "blocked", "evidence": []}],
        "process_ids": [],
        "findings": [],
        "risks": ["The input contract must be established before implementation."],
    },
    "VerificationReport": {
        "status": "blocked",
        "summary": "A required input is missing from the fixed snapshot; "
        "verification is incomplete.",
        "findings": [],
        "affected_paths": [],
        "dependency_paths": [],
        "process_ids": [],
    },
}
