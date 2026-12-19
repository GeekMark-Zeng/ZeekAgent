"""Complete report-format examples without fabricated successful execution evidence."""

from typing import Any

REPORT_EXAMPLES: dict[str, dict[str, Any]] = {
    "AnalysisReport": {
        "user_answer": "The supplied information is insufficient to resolve this question.",
        "summary": "The assignment needs its missing input before a supported conclusion.",
    },
    "DeliveryReport": {
        "user_answer": "I need the agreed input contract before I can finish this part.",
        "status": "blocked",
        "summary": "The required input contract is unavailable; implementation is incomplete.",
        "criteria": [{"criterion_id": "criterion-1", "status": "blocked", "evidence": []}],
        "process_ids": [],
        "findings": [],
        "risks": ["The input contract must be established before implementation."],
    },
    "VerificationReport": {
        "user_answer": "I could not finish this check because a required input is missing.",
        "status": "blocked",
        "summary": "A required input is missing from the fixed snapshot; "
        "verification is incomplete.",
        "findings": [],
        "affected_paths": [],
        "dependency_paths": [],
        "process_ids": [],
    },
}
