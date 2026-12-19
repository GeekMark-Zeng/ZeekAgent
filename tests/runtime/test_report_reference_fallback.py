"""Exhausted citation repair retains exact findings and usable evidence as incomplete."""

import copy
import json

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage

from tests.runtime.test_assertion_citation_repair import original_report
from tests.runtime.test_report_receipt_correction import available, corrected_report, request
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)


@pytest.mark.parametrize("resolved", [False, True])
async def test_one_bad_citation_does_not_discard_other_bound_corrections(resolved):
    original = original_report(sole_reference=True)
    second = copy.deepcopy(original["acceptance_items"][0])
    second["requirement"] = "Reload the independently saved record."
    original["acceptance_items"].append(second)
    preserved = copy.deepcopy(original)
    browser = {"process_id": "process-browser", "browser_step": 3}
    source = {"process_id": "process-tests", "test_path": "storage.test.js", "test_name": "reload"}
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            value = original
        elif calls == 2:
            value = {
                "replacements": [
                    {"item_index": 0, "assertion_index": 0, "reference": browser},
                    {
                        "item_index": 1,
                        "assertion_index": 0,
                        "reference": {"process_id": "process-tests", "test_name": "inline probe"},
                    },
                ]
            }
        else:
            value = {
                "replacements": [
                    {
                        "item_index": 1,
                        "assertion_index": 0,
                        "reference": source
                        if resolved
                        else {"process_id": "foreign", "browser_step": 0},
                    }
                ]
            }
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    report = result.structured_response
    left, right = report["acceptance_items"]
    assert calls == 3 and original == preserved
    assert left["scenario"]["assertions"][0]["process_id"] == "process-browser"
    assert left["scenario"]["assertions"][0]["browser_step"] == 3
    if resolved:
        assert report["status"] == "passed"
        assert right["scenario"]["assertions"][0]["test_path"] == "storage.test.js"
    else:
        assert report["status"] == right["status"] == "blocked"
        assert "scenario" not in right and report.get("user_answer") is None


@pytest.mark.parametrize("status", ["passed", "failed"])
async def test_failed_reference_formatting_keeps_original_outcomes_for_targeted_recovery(status):
    original = original_report()
    original["status"] = original["acceptance_items"][0]["status"] = status
    if status == "failed":
        original["findings"] = ["Visible stock editing does not commit the requested value."]
    unaffected = copy.deepcopy(original["acceptance_items"][0])
    unaffected.update(requirement="An independently observed unchanged operation.", status="passed")
    unaffected["scenario"]["assertions"].pop()
    original["acceptance_items"].append(unaffected)
    preserved = copy.deepcopy(original)
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        if calls > 1:
            assert [tool["function"]["name"] for tool in actual.tools] == ["AssertionCitationPatch"]
        value = (
            original
            if calls == 1
            else {
                "replacements": [
                    {
                        "item_index": 0,
                        "assertion_index": 1,
                        "reference": {"process_id": "misspelled-process?", "browser_step": 3},
                    }
                ]
            }
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    report = result.structured_response
    assert calls == 3
    assert report["status"] == ("failed" if status == "failed" else "blocked")
    assert report["findings"] == original["findings"]
    assert report.get("user_answer") is None
    assert report["acceptance_items"][0]["status"] == report["status"]
    assert (
        report["acceptance_items"][0]["requirement"]
        == original["acceptance_items"][0]["requirement"]
    )
    assert (
        report["acceptance_items"][0]["dependency_paths"]
        == original["acceptance_items"][0]["dependency_paths"]
    )
    assert report["acceptance_items"][0]["scenario"]["assertions"] == [
        original["acceptance_items"][0]["scenario"]["assertions"][0]
    ]
    assert report["acceptance_items"][1] == unaffected
    assert original == preserved


@pytest.mark.parametrize("status", ["passed", "failed"])
async def test_unresolved_requirement_binding_retains_findings_and_marks_missing_outcome(status):
    original = corrected_report()
    original["status"] = original["acceptance_items"][0]["status"] = status
    if status == "failed":
        original["findings"] = ["The narrow view has no visible product entry."]
    preserved = copy.deepcopy(original)
    calls = 0
    output = VerificationOutputFormat(receipt_lookup=available)
    key = "criterion:" + "a" * 64
    output.required_criteria = {key: "Reach products from the narrow entry."}

    async def handle(actual):
        nonlocal calls
        calls += 1
        if calls > 1:
            assert [tool["function"]["name"] for tool in actual.tools] == ["GoalCriterionPatch"]
        value = original if calls == 1 else {"bindings": []}
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await output.awrap_model_call(request(), handle)
    report = result.structured_response
    assert calls == 3
    assert report["status"] == ("failed" if status == "failed" else "blocked")
    assert report["findings"] == original["findings"]
    assert report["process_ids"] == original["process_ids"]
    assert report.get("user_answer") is None
    assert report["acceptance_items"][0] == original["acceptance_items"][0]
    missing = report["acceptance_items"][1]
    assert missing["criterion_id"] == key
    assert missing["requirement"] == output.required_criteria[key]
    assert missing["status"] == "blocked"
    assert missing["process_ids"] == []
    assert original == preserved
