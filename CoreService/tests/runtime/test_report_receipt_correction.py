"""Receipt citation repair cannot replay tools or rewrite established verification facts."""

import copy
import json

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain.agents.structured_output import StructuredOutputValidationError
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage

from zeekagent.modules.agent.internal.runtime.verification_output import (
    VerificationOutputFormat,
    VerificationReportFailure,
)


def result_report():
    return {
        "status": "passed",
        "summary": "The observed persistence regression passed.",
        "user_answer": "The save regression passed; the existing browser boundary is unchanged.",
        "findings": [],
        "affected_paths": [],
        "dependency_paths": ["app.js"],
        "process_ids": ["process-tests", "process-browser"],
        "acceptance_items": [
            {
                "requirement": "Preserve completion after immediate reload",
                "status": "passed",
                "evidence": "The recorded browser check and regression test passed.",
                "dependency_paths": ["app.js"],
                "process_ids": ["process-browser", "process-typo"],
            }
        ],
    }


def corrected_report():
    value = result_report()
    value["acceptance_items"][0]["process_ids"] = ["process-browser"]
    return value


def request():
    return ModelRequest(
        model=FakeListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Report the already observed verification.")],
    )


async def available(identifiers):
    return frozenset(identifiers) & {"process-tests", "process-browser"}


@pytest.mark.parametrize("native_parse_error", [False, True])
async def test_unavailable_citation_is_corrected_without_repeating_execution(native_parse_error):
    calls = []
    lookups = []

    async def lookup(identifiers):
        lookups.append(identifiers)
        return await available(identifiers)

    async def handle(actual):
        calls.append(actual)
        report = result_report() if len(calls) == 1 else corrected_report()
        message = AIMessage(content=json.dumps(report))
        if len(calls) == 1 and native_parse_error:
            raise StructuredOutputValidationError(
                "VerificationReport", ValueError("parser"), message
            )
        if len(calls) > 1:
            assert actual.tools == []
            assert "process-typo" in actual.messages[-1].text
        return ModelResponse(result=[message], structured_response=report)

    result = await VerificationOutputFormat(receipt_lookup=lookup).awrap_model_call(
        request(), handle
    )

    assert len(calls) == 2
    assert lookups == [
        frozenset({"process-tests", "process-browser", "process-typo"}),
        frozenset({"process-tests", "process-browser"}),
    ]
    assert result.structured_response == corrected_report()


@pytest.mark.parametrize(
    "change",
    ["status", "summary", "requirement", "evidence", "paths", "user_answer", "known_citation"],
)
async def test_citation_correction_preserves_verdict_requirements_and_known_evidence(change):
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = result_report() if calls == 1 else corrected_report()
        if calls == 2:
            if change == "status":
                value["status"] = "blocked"
            elif change in {"summary", "user_answer"}:
                value[change] = "Different facts."
            elif change == "paths":
                value["dependency_paths"] = ["app.js", "other.js"]
            elif change == "known_citation":
                value["acceptance_items"][0]["process_ids"] = ["process-tests"]
            else:
                value["acceptance_items"][0][change] = "Different facts."
        if calls > 1:
            assert actual.tools == []
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )

    assert calls == 3
    assert result.structured_response == corrected_report()


async def test_unavailable_citations_exhaust_only_two_report_retries():
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        if calls > 1:
            assert actual.tools == []
        value = result_report()
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    with pytest.raises(VerificationReportFailure) as failure:
        await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(request(), handle)

    assert calls == 3
    assert failure.value.diagnostic.code == "verification_report_invalid"
    assert failure.value.diagnostic.details["reason"] == "invalid_receipt_references"
    assert "receipt citations" in failure.value.diagnostic.message
    assert "unavailable or unowned" in failure.value.diagnostic.message
    assert "process-typo" in failure.value.diagnostic.details["validation_feedback"]


async def test_receipt_lookup_failure_is_not_misreported_as_a_format_error():
    failure = RuntimeError("Storage unavailable.")
    calls = 0

    async def lookup(identifiers):
        raise failure

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = corrected_report()
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    with pytest.raises(RuntimeError) as caught:
        await VerificationOutputFormat(receipt_lookup=lookup).awrap_model_call(request(), handle)

    assert caught.value is failure
    assert calls == 1


async def test_valid_citations_need_no_report_repair_and_do_not_mutate_the_report():
    value = corrected_report()
    original = copy.deepcopy(value)
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )

    assert calls == 1
    assert value == original
    assert result.structured_response == original
