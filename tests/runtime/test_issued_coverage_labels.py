"""One scoped claim can use its issued coverage name without regenerating observations."""

import json

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from tests.runtime.test_goal_report_identity import follow_up
from tests.runtime.test_report_receipt_correction import available, request
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)


async def test_coverage_label_is_restored_without_a_second_request_or_changing_the_verdict():
    report, criteria = follow_up()
    for number, item in enumerate(report["acceptance_items"], 1):
        del item["requirement"]
        item["criterion_id"] = f"criterion:{number}"
    report["acceptance_items"].append(
        {
            **report["acceptance_items"][0],
            "coverage_id": "failure_recovery",
            "status": "blocked",
            "evidence": "Reopening after failure was not tested.",
        }
    )
    item = report["acceptance_items"][-1]
    del item["criterion_id"]
    report.update(status="blocked", user_answer=None)
    calls = []

    async def handle(actual):
        calls.append(actual)
        return ModelResponse(
            result=[AIMessage(content=json.dumps(report))], structured_response=report
        )

    labels = {"failure_recovery": "Check persisted state after a rejected change."}
    result = await VerificationOutputFormat(
        receipt_lookup=available,
        require_items=True,
        required_criteria=criteria,
        compact_criteria=True,
        coverage_labels=labels,
    ).awrap_model_call(request(), handle)
    assert len(calls) == 1
    assert result.structured_response["status"] == "blocked"
    assert result.structured_response["acceptance_items"][-1] == {
        **item,
        "requirement": labels["failure_recovery"],
    }
    assert "requirement" not in report["acceptance_items"][-1]


@pytest.mark.parametrize("problem", ["unknown", "mixed", "unissued", "empty", "no_evidence"])
def test_a_coverage_label_cannot_supply_evidence_or_an_unrelated_criterion(problem):
    report, criteria = follow_up()
    item = report["acceptance_items"][0]
    del item["requirement"]
    item["coverage_id"] = "failure_recovery"
    labels = {"failure_recovery": "Reopen after a failed change."}
    if problem == "unknown":
        item["coverage_id"] = "not_issued"
    if problem == "mixed":
        item["criterion_id"] = "criterion:77"
    if problem == "unissued":
        labels = {"input_types": "Verify invalid types."}
    if problem == "empty":
        item["requirement"] = ""
    if problem == "no_evidence":
        del item["evidence"]
    output = VerificationOutputFormat(
        require_items=True, required_criteria=criteria, coverage_labels=labels
    )
    with pytest.raises(ValidationError):
        output.validate_report(report)
