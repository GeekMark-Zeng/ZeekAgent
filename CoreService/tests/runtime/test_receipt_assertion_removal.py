"""Unsupported assertion removal preserves obligations without manufacturing a pass."""

import copy
import json

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage

from tests.runtime.test_report_receipt_correction import available, request, result_report
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.verification.report_receipt_guard import ReportReceiptGuard
from zeekagent.modules.agent.internal.verification.verification_output import (
    VerificationOutputFormat,
    VerificationReportFailure,
)


def report_with_unavailable_assertion(*, sole=False, status="passed"):
    report = result_report()
    report["status"] = status
    if status == "failed":
        report["findings"] = ["The committed value was lost after reload."]
    item = report["acceptance_items"][0]
    item["status"] = status
    if sole:
        item["process_ids"] = ["process-typo"]
    item["scenario"] = {
        "given": "A committed item and a subsequent failed write.",
        "when": "Perform the next valid write and reload.",
        "then": "Keep the committed data and the successful new value.",
        "observed": "The recorded page checks compared the persisted values.",
        "oracle": "A failed write cannot silently remove committed data.",
        "assertions": [
            *(
                []
                if sole
                else [
                    {
                        "process_id": "process-browser",
                        "browser_step": 3,
                        "test_path": None,
                        "test_name": None,
                    }
                ]
            ),
            {"process_id": "process-typo", "browser_step": 7, "test_path": None, "test_name": None},
        ],
    }
    report["acceptance_items"].append(
        {
            "requirement": "The documented default remains unchanged.",
            "status": "passed",
            "evidence_kind": "inspection",
            "evidence": "Inspected the unchanged default in the current source.",
            "dependency_paths": ["app.js"],
            "process_ids": [],
        }
    )
    return report


@pytest.mark.parametrize("sole", [False, True])
@pytest.mark.parametrize("status", ["passed", "failed"])
async def test_removing_an_unavailable_assertion_returns_concrete_unverified_requirements(
    sole, status
):
    original = report_with_unavailable_assertion(sole=sole, status=status)
    preserved = copy.deepcopy(original)
    calls = []

    async def handle(actual):
        calls.append(actual)
        if len(calls) > 1:
            assert [tool["function"]["name"] for tool in actual.tools] == ["ReceiptCitationPatch"]
        value = (
            original
            if len(calls) == 1
            else {"replacements": [{"unavailable_id": "process-typo", "process_ids": []}]}
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    report = result.structured_response
    assert len(calls) == 2
    assert original == preserved
    assert report["status"] == ("blocked" if status == "passed" else "failed")
    assert report["summary"] == original["summary"]
    assert report["findings"] == original["findings"]
    assert "process-typo" not in report["process_ids"]
    assert len(report["acceptance_items"]) == 2
    assert report["acceptance_items"][1] == original["acceptance_items"][1]
    item = report["acceptance_items"][0]
    for key in ["requirement", "evidence", "dependency_paths"]:
        assert item[key] == original["acceptance_items"][0][key]
    assert item["status"] == ("blocked" if status == "passed" else "failed")
    if sole:
        assert item["process_ids"] == []
        assert "scenario" not in item
    else:
        expected = copy.deepcopy(original["acceptance_items"][0]["scenario"])
        expected["assertions"].pop()
        assert item["scenario"] == expected
    if status == "passed":
        assert not report.get("user_answer")


async def test_one_assertion_cannot_be_reassigned_to_multiple_receipts():
    original = report_with_unavailable_assertion()
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = (
            original
            if calls == 1
            else {
                "replacements": [
                    {
                        "unavailable_id": "process-typo",
                        "process_ids": ["process-tests", "process-browser"],
                    }
                ]
            }
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    with pytest.raises(VerificationReportFailure, match="receipt citations"):
        await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(request(), handle)
    assert calls == 3


async def test_caller_cannot_upgrade_a_service_downgrade_or_mutate_its_frozen_result():
    guard = ReportReceiptGuard(available)
    original = report_with_unavailable_assertion()
    original["process_ids"].append("process-typo")
    assert await guard.check(VerificationReport.model_validate(original))
    patched = guard.patch({"replacements": [{"unavailable_id": "process-typo", "process_ids": []}]})
    assert await guard.check(patched) is None
    patched.acceptance_items[0].status = "passed"
    patched.status = "passed"
    assert "preserve every recorded fact" in await guard.check(patched)
