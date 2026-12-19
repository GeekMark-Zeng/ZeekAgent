"""Goal outcomes must account for individual observable requirements."""

import pytest

from tests.runtime.test_verification_graph import report
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)


def test_goal_cannot_claim_a_pass_without_itemized_acceptance_evidence():
    with pytest.raises(ValueError, match="acceptance_items"):
        VerificationOutputFormat(require_items=True).validate_report(report())


def test_goal_accepts_explicit_criteria_and_preserves_environment_blockers():
    formatter = VerificationOutputFormat(require_items=True)
    result = formatter.validate_report(
        {
            **report(),
            "acceptance_items": [
                {
                    "requirement": "The saved value survives reload.",
                    "status": "passed",
                    "evidence": "The restored value matches the saved value.",
                    "dependency_paths": ["app.py"],
                    "process_ids": [],
                }
            ],
        }
    )
    assert result.acceptance_items[0].status == "passed"
    assert formatter.validate_report(report("blocked")).status == "blocked"
    assert VerificationOutputFormat().validate_report(report()).status == "passed"
