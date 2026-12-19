"""Formatting recovery projects saved evidence without replaying the full tool transcript."""

import json
from typing import Literal

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import BaseModel

from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)


async def test_format_repair_can_complete_receipt_index_without_changing_recorded_failure():
    original = {
        "status": "failed",
        "summary": "A valid decimal price was rejected by the actual page.",
        "user_answer": "The price validation still needs repair.",
        "findings": ["The product form rejects 0.29."],
        "affected_paths": ["app.js"],
        "dependency_paths": ["app.js"],
        "process_ids": ["process-tests"],
        "acceptance_items": [
            {
                "requirement": "Accept valid decimal prices",
                "status": "failed",
                "dependency_paths": ["app.js"],
                "process_ids": ["process-browser"],
            }
        ],
    }
    calls = 0
    inspected = []

    async def lookup(identifiers, passing=False):
        inspected.append(identifiers)
        assert not passing
        return identifiers & {"process-tests", "process-browser"}

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = json.loads(json.dumps(original))
        if calls > 1:
            assert {tool["function"]["name"] for tool in actual.tools} <= {"VerificationReport"}
            value["acceptance_items"][0]["evidence"] = (
                "The recorded page rejected the submitted price."
            )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    request = ModelRequest(
        model=FakeListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Report the observed check without executing it again.")],
    )
    result = await VerificationOutputFormat(receipt_lookup=lookup).awrap_model_call(request, handle)
    expected = json.loads(json.dumps(original))
    expected["process_ids"].append("process-browser")
    expected["acceptance_items"][0]["evidence"] = "The recorded page rejected the submitted price."
    assert result.structured_response == expected
    assert calls == 2
    assert inspected == [frozenset({"process-tests", "process-browser"})]


@pytest.mark.parametrize("invalid_receipt", [False, True])
async def test_report_format_repairs_quotes_but_preserves_receipt_attribution(invalid_receipt):
    report = {
        "status": "passed",
        "summary": 'Observed `verify_text("Completed")` on the real page.',
        "findings": [],
        "affected_paths": [],
        "dependency_paths": ["index.html"],
        "process_ids": ["process-existing"],
        "acceptance_items": [
            {
                "requirement": "Completion screen",
                "status": "passed",
                "evidence": "The existing process checked the actual screen.",
                "dependency_paths": ["index.html"],
                "process_ids": ["process-existing"],
            }
        ],
    }
    original = json.loads(json.dumps(report))
    if invalid_receipt:
        original["acceptance_items"][0]["process_ids"] = ["process-typo"]
    malformed = json.dumps(original).replace('\\"Completed\\"', '"Completed"')
    calls = []

    async def handle(request):
        calls.append(request)
        assert len(calls) == 1, "Index completion must preserve the original receipt attribution."
        return ModelResponse(result=[AIMessage(content=malformed)])

    request = ModelRequest(
        model=FakeListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Report the already verified page.")],
    )
    output = await VerificationOutputFormat().awrap_model_call(request, handle)
    assert len(calls) == 1
    expected = {
        **original,
        "process_ids": ["process-existing", "process-typo"]
        if invalid_receipt
        else ["process-existing"],
    }
    assert output.structured_response == expected
    assert output.result[0].content == malformed


async def test_identical_duplicate_field_does_not_erase_outcome_during_id_format_repair():
    valid = {
        "status": "passed",
        "summary": "The observed behavior and existing regression coverage passed.",
        "findings": [],
        "affected_paths": [],
        "dependency_paths": ["tests/app.test.js"],
        "process_ids": ["process-existing"],
        "acceptance_items": [
            {
                "obligation_id": "test-change:" + "a" * 64,
                "requirement": "Preserve existing assertions",
                "status": "passed",
                "evidence": "Compared old assertions and the successful current test receipt.",
                "dependency_paths": ["tests/app.test.js"],
                "process_ids": ["process-existing"],
            }
        ],
    }
    original = json.loads(json.dumps(valid))
    original["acceptance_items"][0]["obligation_id"] = "test-change:short"
    text = json.dumps(original).replace('"findings": []', '"findings": [], "findings": []')
    calls = []

    async def handle(request):
        calls.append(request)
        if len(calls) == 1:
            return ModelResponse(result=[AIMessage(content=text)])
        assert request.tools == []
        saved = json.loads(request.messages[-1].text.rsplit("\n", 1)[-1])
        assert saved["original_report"]["unchanged_fields"]["status"] == "passed"
        return ModelResponse(result=[AIMessage(content=json.dumps(valid))])

    result = await VerificationOutputFormat().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[], profile={"tool_calling": True}),
            messages=[HumanMessage(content="Report only the already observed verification.")],
        ),
        handle,
    )
    assert len(calls) == 2
    assert result.structured_response == valid


@pytest.mark.parametrize("native_rejection", [False, True])
@pytest.mark.parametrize("original_answer", [None, "The pause control still needs correction."])
async def test_format_repair_restores_frozen_facts_without_requiring_the_model_to_copy_them(
    native_rejection,
    original_answer,
):
    from langchain.agents.structured_output import StructuredOutputValidationError

    original = {
        "status": "failed",
        "summary": "The observed pause control has an incorrect accessible name.",
        "findings": ["The paused control announces the wrong action."],
        "affected_paths": ["../app.js"],
        "dependency_paths": ["app.js"],
        "process_ids": ["process-original"],
        "acceptance_items": [
            {
                "requirement": "The control announces its actual action",
                "status": "failed",
                "evidence": "The executed observation found a mismatched name.",
                "dependency_paths": ["app.js"],
                "process_ids": ["process-original"],
            }
        ],
    }
    if original_answer:
        original["user_answer"] = original_answer
    reformatted = {
        **original,
        "status": "passed",
        "summary": "A rewritten summary is not authoritative.",
        "findings": [],
        "affected_paths": ["app.js"],
        "process_ids": [],
        "acceptance_items": [],
        "user_answer": "All checks passed; no issues remain.",
    }
    calls = []

    async def handle(request):
        calls.append(request)
        if len(calls) > 1:
            assert request.tools == []
            if native_rejection:
                output = AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "report-format",
                            "name": "VerificationReport",
                            "args": {**reformatted, "status": "invalid-proposed-value"},
                        }
                    ],
                )
                raise StructuredOutputValidationError(
                    "VerificationReport", ValueError("Invalid proposed status."), output
                )
        value = original if len(calls) == 1 else reformatted
        return ModelResponse(result=[AIMessage(content=json.dumps(value))])

    result = await VerificationOutputFormat().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[], profile={"tool_calling": True}),
            messages=[HumanMessage(content="Report the already observed failure.")],
        ),
        handle,
    )
    assert len(calls) == 2
    assert result.structured_response == {**original, "affected_paths": ["app.js"]}


@pytest.mark.parametrize(
    "text",
    [
        'The report passed: `verify("Completed")`.',
        '{"status":"passed","summary":"`verify("Completed")`"',
        '{"status":"passed","summary":"`x", "status":"failed", "x":"y`"}',
        '{"status":"failed","summary":"`verify("Completed")`","status":"passed"}',
        '{"status":"passed","summary":"ok","findings":[],"findings":["defect"]}',
        '{"value":1,"value":true}',
        '{"status":"passed","summary":"Unescaped "Completed" outside inline code"}',
    ],
)
def test_ambiguous_or_incomplete_report_text_is_not_locally_reinterpreted(text):
    from zeekagent.verification.report_json import read_report_json

    assert read_report_json(text) is None


async def test_format_repair_keeps_summaries_mail_and_mode_constraints_verbatim():
    summary = HumanMessage(
        content="Original user constraint: preserve keyboard remapping.",
        additional_kwargs={"zeek_summary_artifact": "summary-original"},
    )
    mail = HumanMessage(
        content="Clarification: validation must cover touch controls as well.",
        additional_kwargs={"zeek_runtime_context": "task_mail"},
    )
    transition = HumanMessage(
        content="Original developer still owns input.py after the mode switch.",
        additional_kwargs={"zeek_runtime_context": "mode_transition"},
    )
    assignment = HumanMessage(content="Produce the verification report.")
    original = [summary, assignment, mail, transition]
    calls = []
    report = {
        "status": "blocked",
        "summary": "The required touch check is unavailable.",
        "findings": [],
        "affected_paths": [],
        "dependency_paths": [],
        "process_ids": [],
    }

    async def handle(request):
        calls.append(request)
        if len(calls) == 1:
            return ModelResponse(result=[AIMessage(content="The check is blocked.")])
        for saved in original:
            assert any(message == saved for message in request.messages)
        assert request.tools == []
        return ModelResponse(result=[AIMessage(content="done")], structured_response=report)

    result = await VerificationOutputFormat().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=["unused"], profile={"tool_calling": True}),
            messages=original,
        ),
        handle,
    )
    assert result.structured_response == report


@pytest.mark.parametrize("developer", [False, True])
async def test_unstructured_first_report_cannot_be_repaired_into_a_success_claim(developer):
    from zeekagent.adapters.engines.langgraph.verification.verification_output import (
        ReportOutputFormat,
    )
    from zeekagent.domain.task_reports import DeliveryReport

    claimed = (
        {
            "status": "ready",
            "summary": "Implementation is ready.",
            "criteria": [
                {"criterion_id": "criterion-1", "status": "passed", "evidence": ["app.py"]}
            ],
            "process_ids": [],
            "findings": [],
            "risks": [],
        }
        if developer
        else {
            "status": "passed",
            "summary": "Tests passed.",
            "findings": [],
            "affected_paths": [],
            "dependency_paths": [],
            "process_ids": [],
        }
    )
    claimed["user_answer"] = "Everything passed and is ready."
    first = "## Result\nFAILED: the collision test failed; do not claim completion."
    calls = []

    async def handle(request):
        calls.append(request)
        if len(calls) == 1:
            return ModelResponse(result=[AIMessage(content=first)])
        assert first.splitlines()[-1] in "\n".join(message.text for message in request.messages)
        assert request.tools == []
        return ModelResponse(result=[AIMessage(content="done")], structured_response=claimed)

    middleware = ReportOutputFormat(DeliveryReport) if developer else VerificationOutputFormat()
    result = await middleware.awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=["unused"], profile={"tool_calling": True}),
            messages=[HumanMessage(content="Verify the actual behavior.")],
        ),
        handle,
    )
    assert len(calls) == 2
    assert result.structured_response["status"] == "blocked"
    assert "user_answer" not in result.structured_response
    assert "format" in result.structured_response["summary"].lower()


async def test_format_repair_keeps_assignment_and_evidence_without_large_completed_tool_payloads():
    assignment = HumanMessage(content="Review app.py and preserve the acceptance conditions.")
    original = [assignment]
    for index in range(10):
        original.extend(
            [
                AIMessage(
                    content="Read the existing implementation.",
                    tool_calls=[
                        {"id": str(index), "name": "read_file", "args": {"path": "app.py"}}
                    ],
                ),
                ToolMessage(
                    content='{"path":"app.py","digest":"sha256:abc","text":"'
                    + "large source body " * 2000
                    + '"}',
                    tool_call_id=str(index),
                ),
            ]
        )
    original.append(
        ToolMessage(content='{"process_id":"process-real","exit_code":0}', tool_call_id="check")
    )
    calls = []
    report = {
        "status": "passed",
        "summary": "Observed tests passed.",
        "findings": [],
        "affected_paths": [],
        "dependency_paths": ["app.py"],
        "process_ids": ["process-real"],
    }

    async def handle(request):
        calls.append(request)
        if len(calls) == 1:
            invalid = {**report, "affected_paths": ["../outside.py"]}
            return ModelResponse(
                result=[AIMessage(content=json.dumps(invalid))], structured_response=invalid
            )
        text = "\n".join(message.text for message in request.messages)
        assert assignment.content in text
        assert "process-real" in text and "app.py" in text
        assert "large source body " * 100 not in text
        assert "omitted" in text
        assert len(text) < 12000
        assert request.tools == []
        return ModelResponse(result=[AIMessage(content="done")], structured_response=report)

    result = await VerificationOutputFormat().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=["unused"], profile={"tool_calling": True}),
            messages=original,
        ),
        handle,
    )
    assert result.structured_response == report
    assert len(original) == 22
    assert len(calls) == 2


async def test_generic_report_repair_preserves_fields_with_nested_schema_references():
    from zeekagent.adapters.engines.langgraph.verification.verification_output import (
        ReportOutputFormat,
    )

    class Evidence(BaseModel):
        source: str

    class DevelopmentReport(BaseModel):
        status: Literal["ready", "blocked"]
        evidence: list[Evidence]
        detail: int

    invalid = {"status": "blocked", "evidence": [{"source": "existing"}], "detail": "bad"}
    calls = 0

    async def handle(request):
        nonlocal calls
        calls += 1
        result = (
            invalid
            if calls == 1
            else {**invalid, "status": "ready", "detail": 1}
            if calls == 2
            else {**invalid, "detail": 1}
        )
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[{"id": "r", "name": "DevelopmentReport", "args": result}],
                )
            ],
            structured_response=result,
        )

    output = await ReportOutputFormat(
        DevelopmentReport, immutable_fields=("status", "evidence")
    ).awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=["unused"], profile={"tool_calling": True}),
            messages=[HumanMessage(content="Report the existing development result.")],
        ),
        handle,
    )
    assert calls == 2
    assert output.structured_response == {**invalid, "detail": 1}
