"""Omitted receipt indexes are derivable from declared assertions, not new evidence."""

import copy
import json

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage

from tests.runtime.test_assertion_citation_repair import original_report
from tests.runtime.test_report_receipt_correction import available, request
from zeekagent.modules.agent.internal.runtime.verification_output import (
    VerificationOutputFormat,
    VerificationReportFailure,
)


@pytest.mark.parametrize("status", ["passed", "failed"])
@pytest.mark.parametrize("retry", [False, True])
async def test_missing_item_index_preserves_facts_without_a_separate_citation_retry(status, retry):
    original = original_report()
    original["status"] = status
    if status == "failed":
        original["findings"] = ["The retained state changed after the failed transaction."]
    item = original["acceptance_items"][0]
    item["status"] = status
    item["scenario"]["assertions"].pop()
    original["process_ids"] = ["process-browser", "process-tests"]
    item.pop("process_ids")
    if retry:
        original.pop("affected_paths")
    saved = copy.deepcopy(original)
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = copy.deepcopy(original)
        if calls > 1:
            value["affected_paths"] = []
            value["acceptance_items"][0]["process_ids"] = ["process-browser"]
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    expected = copy.deepcopy(original)
    expected["acceptance_items"][0]["process_ids"] = ["process-browser"]
    if retry:
        expected["affected_paths"] = []
    assert result.structured_response == expected
    assert original == saved
    assert calls == (2 if retry else 1)


@pytest.mark.parametrize("defect", ["explicit_empty", "undeclared_receipt"])
async def test_index_completion_cannot_expand_a_declared_item_scope(defect):
    value = original_report()
    item = value["acceptance_items"][0]
    item["scenario"]["assertions"].pop()
    value["process_ids"] = (
        ["process-tests"] if defect == "undeclared_receipt" else ["process-browser"]
    )
    item.pop("process_ids")
    if defect == "explicit_empty":
        item["process_ids"] = []

    async def handle(actual):
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    with pytest.raises(VerificationReportFailure):
        await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(request(), handle)
