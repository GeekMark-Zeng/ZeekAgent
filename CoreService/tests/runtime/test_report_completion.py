"""Agent completion is an explicit typed action, separate from coordination blockers."""

import json
import re

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain.agents.structured_output import OutputToolBinding, ToolStrategy
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from tests.runtime.test_task_delivery import delivery
from tests.runtime.test_verification_graph import report
from zeekagent.domain.task_reports import DeliveryReport
from zeekagent.domain.verification import VerificationReport
from zeekagent.runtime.verification_output import ReportOutputFormat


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
