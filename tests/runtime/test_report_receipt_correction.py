"""Receipt citation repair cannot replay tools or rewrite established verification facts."""

import copy
import json

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain.agents.structured_output import StructuredOutputValidationError
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage

from zeekagent.adapters.engines.langgraph.verification.verification_output import (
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


def citation_patch():
    return {"replacements": [{"unavailable_id": "process-typo", "process_ids": []}]}


def request():
    return ModelRequest(
        model=FakeListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Report the already observed verification.")],
    )


async def test_report_reuses_the_exact_known_receipt_stated_in_the_same_observation():
    receipt = "process_7e92ed78fb29483eae45e66bd1dff352"
    wrong = "process_7e92ed78fb29483eae8cacafb232885b"
    original = result_report()
    original["process_ids"] = ["process-tests", receipt]
    item = original["acceptance_items"][0]
    item["process_ids"] = [wrong]
    item["evidence"] = f"The reload assertion in `{receipt}` passed with the same record."
    calls = []

    async def lookup(ids, passing=False):
        return ids & {"process-tests", receipt}

    async def handle(actual):
        calls.append(actual)
        value = original if len(calls) == 1 else {"replacements": []}
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=lookup).awrap_model_call(
        request(), handle
    )
    assert result.structured_response == {
        **original,
        "acceptance_items": [{**item, "process_ids": [receipt]}],
    }
    assert len(calls) == 1


@pytest.mark.parametrize("conflict", ["ambiguous", "unavailable"])
async def test_report_only_recovers_a_unique_already_available_receipt(conflict):
    first = "process_7e92ed78fb29483ea1111111111111111"
    second = "process_7e92ed78fb29483ea2222222222222222"
    wrong = "process_7e92ed78fb29483ea3333333333333333"
    original = result_report()
    original["process_ids"] = ["process-tests", first, second]
    item = original["acceptance_items"][0]
    item["process_ids"] = [wrong]
    item["evidence"] = (
        f"The assertion uses `{first}` and `{second}`."
        if conflict == "ambiguous"
        else f"The assertion uses `{second}`."
    )
    calls = 0

    async def lookup(ids, passing=False):
        known = {"process-tests", first}
        if conflict == "ambiguous":
            known.add(second)
        return ids & known

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = original if calls == 1 else {"replacements": []}
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    with pytest.raises(VerificationReportFailure):
        await VerificationOutputFormat(receipt_lookup=lookup).awrap_model_call(request(), handle)


async def test_superseded_failed_probe_is_corrected_in_place_without_a_new_review():
    original = result_report()
    original["acceptance_items"][0]["process_ids"] = ["process-browser", "failed-probe"]
    calls = []
    original_ids = {"process-tests", "process-browser", "failed-probe"}

    async def lookup(ids, passing=False):
        return ids & ({"process-tests", "process-browser"} if passing else original_ids)

    async def handle(actual):
        calls.append(actual)
        if len(calls) == 1:
            value = original
        else:
            assert [tool["function"]["name"] for tool in actual.tools] == ["ReceiptCitationPatch"]
            value = {"replacements": [{"unavailable_id": "failed-probe", "process_ids": []}]}
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    response = await VerificationOutputFormat(receipt_lookup=lookup).awrap_model_call(
        request(), handle
    )
    assert response.structured_response == corrected_report()
    assert len(calls) == 2


async def test_citation_correction_cannot_erase_the_only_execution_for_a_passing_item():
    original = result_report()
    original["acceptance_items"][0]["process_ids"] = ["failed-probe"]

    async def lookup(ids, passing=False):
        return ids & ({"process-tests", "process-browser"} if passing else ids)

    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = (
            original
            if calls == 1
            else {"replacements": [{"unavailable_id": "failed-probe", "process_ids": []}]}
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    with pytest.raises(VerificationReportFailure):
        await VerificationOutputFormat(receipt_lookup=lookup).awrap_model_call(request(), handle)
    assert calls == 3


async def available(identifiers, passing=False):
    return frozenset(identifiers) & {"process-tests", "process-browser"}


@pytest.mark.parametrize("tool_calling", [True, False])
async def test_citation_repair_accepts_only_a_small_patch_and_reuses_all_original_facts(
    tool_calling,
):
    original = result_report()
    retained = copy.deepcopy(original)
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            value = original
        else:
            assert [tool["function"]["name"] for tool in actual.tools] == (
                ["ReceiptCitationPatch"] if tool_calling else []
            )
            value = {"replacements": [{"unavailable_id": "process-typo", "process_ids": []}]}
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    current = request()
    current.model.profile = {"tool_calling": tool_calling, "structured_output": True}
    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        current, handle
    )
    assert calls == 2
    assert result.structured_response == corrected_report()
    assert original == retained


async def test_citation_patch_can_replace_an_unavailable_id_with_an_observed_receipt():
    calls = 0

    async def lookup(identifiers, passing=False):
        return identifiers & {"process-tests", "process-browser", "process-observed"}

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = (
            result_report()
            if calls == 1
            else {
                "replacements": [
                    {"unavailable_id": "process-typo", "process_ids": ["process-observed"]}
                ]
            }
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=lookup).awrap_model_call(
        request(), handle
    )
    expected = result_report()
    expected["process_ids"].append("process-observed")
    expected["acceptance_items"][0]["process_ids"] = ["process-browser", "process-observed"]
    assert result.structured_response == expected
    assert calls == 2


async def test_native_patch_parser_recovery_cannot_establish_an_originally_missing_verdict():
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = result_report()
        value["process_ids"].append("process-typo")
        if calls == 1:
            value.pop("status")
        if calls == 3:
            raise StructuredOutputValidationError(
                "ReceiptCitationPatch",
                ValueError("parser"),
                AIMessage(content=json.dumps(citation_patch())),
            )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    assert result.structured_response["status"] == "blocked"
    assert result.structured_response["process_ids"] == ["process-tests", "process-browser"]
    assert calls == 3


@pytest.mark.parametrize("native_parse_error", [False, True])
async def test_unavailable_citation_is_corrected_without_repeating_execution(native_parse_error):
    calls = []
    lookups = []

    async def lookup(identifiers, passing=False):
        lookups.append(identifiers)
        return await available(identifiers)

    async def handle(actual):
        calls.append(actual)
        report = result_report() if len(calls) == 1 else citation_patch()
        message = AIMessage(content=json.dumps(report))
        if len(calls) == 1 and native_parse_error:
            raise StructuredOutputValidationError(
                "VerificationReport", ValueError("parser"), message
            )
        if len(calls) > 1:
            assert [tool["function"]["name"] for tool in actual.tools] == ["ReceiptCitationPatch"]
            assert any("process-typo" in message.text for message in actual.messages)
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
        value = result_report() if calls == 1 else citation_patch()
        if calls == 2:
            if change == "known_citation":
                value["replacements"][0]["unavailable_id"] = "process-browser"
            else:
                value[change] = "Forbidden replacement of established facts."
        if calls > 1:
            assert [tool["function"]["name"] for tool in actual.tools] == ["ReceiptCitationPatch"]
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
            assert [tool["function"]["name"] for tool in actual.tools] == ["ReceiptCitationPatch"]
        value = (
            result_report()
            if calls == 1
            else {
                "replacements": [
                    {"unavailable_id": "process-typo", "process_ids": ["process-missing"]}
                ]
            }
        )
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
    assert "process-missing" in failure.value.diagnostic.details["validation_feedback"]


async def test_receipt_lookup_failure_is_not_misreported_as_a_format_error():
    failure = RuntimeError("Storage unavailable.")
    calls = 0

    async def lookup(identifiers, passing=False):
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


async def test_citation_patch_uses_the_automatic_report_tool_without_exposing_execution_tools():
    calls = 0
    model = FakeListChatModel(
        responses=[],
        profile={"tool_calling": True},
        metadata={
            "zeek_capabilities": {"native_schema": False, "forced_tools": False, "json_mode": False}
        },
    )

    async def handle(actual):
        nonlocal calls
        calls += 1
        name = "VerificationReport" if calls == 1 else "ReceiptCitationPatch"
        assert actual.tool_choice == "auto"
        assert [tool["function"]["name"] for tool in actual.tools] == [name]
        value = result_report() if calls == 1 else citation_patch()
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": f"report-{calls}",
                            "name": name,
                            "args": value,
                        }
                    ],
                )
            ]
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request().override(model=model), handle
    )
    assert calls == 2
    assert result.structured_response == corrected_report()
