"""Agent completion is an explicit typed action, separate from coordination blockers."""

import json
import re

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain.agents.structured_output import (
    OutputToolBinding,
    StructuredOutputValidationError,
    ToolStrategy,
)
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from tests.runtime.test_task_delivery import delivery
from tests.runtime.test_verification_graph import report
from zeekagent.adapters.engines.langgraph.verification.verification_output import ReportOutputFormat
from zeekagent.adapters.engines.runtime.agent.internal.tasks.task_results import task_result
from zeekagent.domain.agent_reports import AnalysisReport
from zeekagent.domain.execution import Invocation
from zeekagent.domain.task_reports import DeliveryReport
from zeekagent.domain.verification import VerificationReport


@pytest.mark.parametrize("schema", [DeliveryReport, VerificationReport, AnalysisReport])
def test_live_completion_requires_a_nonblank_user_answer_and_technical_summary(schema):
    from jsonschema import Draft202012Validator

    definition = ReportOutputFormat(schema).schema
    assert {"user_answer", "summary"} <= set(definition["required"])
    answer = Draft202012Validator(definition["properties"]["user_answer"])
    assert answer.is_valid("The assigned work is ready for review.")
    assert not any(answer.is_valid(value) for value in [None, "", "   ", 3, {}])


async def test_completion_tool_is_explicit_even_with_provider_json_support():
    model = FakeMessagesListChatModel(
        responses=[], profile={"tool_calling": True, "structured_output": True}
    )
    request = ModelRequest(model=model, messages=[HumanMessage(content="Implement the task.")])
    report = DeliveryReport.model_validate(delivery())

    async def handler(actual):
        assert isinstance(actual.response_format, ToolStrategy)
        return ModelResponse(result=[AIMessage(content="")], structured_response=report)

    response = await ReportOutputFormat(DeliveryReport).awrap_model_call(request, handler)
    assert response.structured_response == report.model_dump(mode="json")


async def test_valid_json_completion_is_validated_locally_without_another_model_call():
    model = FakeMessagesListChatModel(responses=[], profile={"tool_calling": True})
    request = ModelRequest(model=model, messages=[HumanMessage(content="Deliver the task.")])
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        assert calls == 1, "A complete valid report must not trigger format-only generation."
        return ModelResponse(result=[AIMessage(content=json.dumps(delivery()))])

    response = await ReportOutputFormat(DeliveryReport).awrap_model_call(request, handler)
    assert response.structured_response["status"] == "ready"
    assert calls == 1


@pytest.mark.parametrize(
    "schema,payload",
    [(AnalysisReport, "The interface needs no split."), (DeliveryReport, json.dumps(delivery()))],
)
async def test_native_presentation_rejection_does_not_regenerate_valid_work(schema, payload):
    model = FakeMessagesListChatModel(responses=[], profile={"tool_calling": True})
    request = ModelRequest(model=model, messages=[HumanMessage(content="Finish your assignment.")])
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        assert calls == 1
        raise StructuredOutputValidationError(
            schema.__name__, ValueError("native format mismatch"), AIMessage(content=payload)
        )

    response = await ReportOutputFormat(schema).awrap_model_call(request, handler)
    expected = (
        {"summary": payload, "user_answer": payload} if schema is AnalysisReport else delivery()
    )
    assert response.structured_response == expected


async def test_analysis_format_repair_does_not_request_a_verification_verdict():
    model = FakeMessagesListChatModel(responses=[], profile={"tool_calling": True})
    request = ModelRequest(model=model, messages=[HumanMessage(content="Explain the expression.")])
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ModelResponse(result=[AIMessage(content='{"summary": 4}')])
        assert calls == 2
        assert actual.tools == []
        prompt = actual.messages[-1].content
        assert "return blocked" not in prompt
        assert "process IDs" not in prompt
        return ModelResponse(
            result=[AIMessage(content="")],
            structured_response={
                "summary": "Addition was requested.",
                "user_answer": "Use addition.",
            },
        )

    result = await ReportOutputFormat(AnalysisReport).awrap_model_call(request, handler)
    assert result.structured_response == {
        "summary": "Addition was requested.",
        "user_answer": "Use addition.",
    }
    assert calls == 2


@pytest.mark.parametrize(
    "schema,payload", [(DeliveryReport, delivery()), (VerificationReport, report())]
)
async def test_report_repair_names_invalid_fields_without_repeating_execution(schema, payload):
    model = FakeMessagesListChatModel(responses=[], profile={"tool_calling": True})
    request = ModelRequest(
        model=model, messages=[HumanMessage(content="Report the observed result.")]
    )
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ModelResponse(
                result=[
                    AIMessage(
                        content=json.dumps({**payload, "process_ids": "private-invalid-value"})
                    )
                ]
            )
        assert calls == 2
        assert actual.tools == []
        diagnostic = actual.messages[-1].content.split("The following is prior output data")[0]
        assert "process_ids" in diagnostic and "valid list" in diagnostic
        assert "private-invalid-value" not in diagnostic
        return ModelResponse(
            result=[AIMessage(content="")], structured_response=schema.model_validate(payload)
        )

    response = await ReportOutputFormat(schema).awrap_model_call(request, handler)
    assert calls == 2
    assert response.structured_response == payload


@pytest.mark.parametrize("schema", [DeliveryReport, VerificationReport])
def test_report_format_includes_a_schema_valid_example_without_claiming_evidence(schema):
    middleware = ReportOutputFormat(schema)
    strategy = ToolStrategy(middleware.schema)
    tool = OutputToolBinding.from_schema_spec(strategy.schema_specs[0]).tool
    description = convert_to_openai_tool(tool)["function"]["description"]
    samples = re.findall(r"```json\n(.*?)\n```", description, re.S)
    assert samples
    for sample in samples:
        schema.model_validate(json.loads(sample))
    assert "observed outcome" in description and "not execution evidence" in description


@pytest.mark.parametrize(
    "schema,payload", [(DeliveryReport, delivery()), (VerificationReport, report())]
)
async def test_human_answer_and_machine_evidence_complete_in_one_model_call(schema, payload):
    model = FakeMessagesListChatModel(responses=[], profile={"tool_calling": True})
    request = ModelRequest(model=model, messages=[HumanMessage(content="Report your work.")])
    answer = "The assigned checks passed. The coordinator will review the overall delivery."
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        assert calls == 1, "Separating presentation must not require another generation."
        return ModelResponse(
            result=[AIMessage(content=json.dumps({**payload, "user_answer": answer}))]
        )

    response = await ReportOutputFormat(schema).awrap_model_call(request, handler)
    assert response.structured_response == {**payload, "user_answer": answer}
    invocation = Invocation.model_construct(
        id="child",
        task_id="task",
        status="succeeded",
        summary=payload["summary"],
        structured_result=response.structured_response,
        artifact_ids=["saved-evidence"],
    )
    projected = task_result(invocation, "session")
    assert projected["structured_result"] == payload
    assert projected["summary"] == payload["summary"]
    assert projected["artifact_ids"] == ["saved-evidence"]
    assert invocation.structured_result["user_answer"] == answer
    assert task_result(invocation, "session") == projected


def test_human_answer_cannot_turn_missing_evidence_into_ready_delivery():
    from pydantic import ValidationError

    payload = {**delivery(), "user_answer": "Everything is done!"}
    payload["criteria"] = [{"criterion_id": "criterion-1", "status": "blocked", "evidence": []}]
    with pytest.raises(ValidationError, match="Ready delivery requires evidence"):
        DeliveryReport.model_validate(payload)


@pytest.mark.parametrize("answer", ["A readable result.", None])
def test_coordinator_knows_the_answer_is_separate_without_copying_it(answer):
    invocation = Invocation.model_construct(
        id="child",
        task_id="task",
        status="succeeded",
        artifact_ids=[],
        summary="Evidence",
        structured_result={"summary": "Evidence", **({"user_answer": answer} if answer else {})},
    )
    result = task_result(invocation, "session")
    assert result["structured_result"] == {"summary": "Evidence"}
    assert result["user_output"]["available"] is True
    assert result["user_output"]["source"] == ("model" if answer else "recorded_result")
    assert result["user_output"]["channel"] == "subagent_answer"
    assert "omitted" in result["user_output"]["note"]
    assert "acceptance evidence" in result["user_output"]["note"]
    assert "A readable result." not in json.dumps(result)
    invocation.status = "running"
    assert "user_output" not in task_result(invocation, "session")
