"""Structured replies honor provider restrictions without replaying tool effects."""

import json

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain.agents.structured_output import AutoStrategy
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import BaseModel

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.structured_output import (
    StructuredOutputFormat,
)
from zeekagent.adapters.models.internal.integrations.model_capabilities import (
    capability_catalog,
    provider_capabilities,
)
from zeekagent.domain.provider_integrations import builtin_integrations


class Answer(BaseModel):
    value: int


class LocalModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self.bind(tools=tools, **kwargs)


def selected_model():
    capabilities = provider_capabilities("chatdeepseek", "openai_chat")
    profile = {"tool_calling": True, "structured_output": False, "reasoning_output": True}
    return LocalModel(
        responses=[AIMessage(content='{"value": 7}')],
        profile=profile,
        metadata=capabilities.model_metadata(profile),
    )


def test_every_builtin_has_an_explicit_capability_policy():
    assert set(capability_catalog()) == {item.id for item in builtin_integrations().items}
    for item in builtin_integrations().items:
        for protocol in item.supported_protocols:
            capabilities = provider_capabilities(item.id, protocol)
            assert capabilities.integration_id == item.id
            assert capabilities.protocol == protocol


async def test_thinking_deepseek_uses_validated_json_without_forcing_a_tool():
    original = HumanMessage(content="Classify without changing app.py.")
    calls = []

    async def handle(request):
        calls.append(request)
        assert request.response_format is None
        assert request.tool_choice is None
        assert request.model_settings["response_format"] == {"type": "json_object"}
        assert original in request.messages
        return ModelResponse(result=[AIMessage(content='{"value": 7}')])

    request = ModelRequest(model=selected_model(), messages=[original])
    response = await StructuredOutputFormat(Answer).awrap_model_call(request, handle)
    assert response.structured_response == {"value": 7}
    assert len(calls) == 1
    assert request.model_settings == {}


async def test_invalid_json_repairs_are_bounded_and_preserve_completed_tool_messages():
    saved = ToolMessage(content="Write already committed.", tool_call_id="completed-write")
    calls = []

    async def handle(request):
        calls.append(request)
        assert saved in request.messages
        if len(calls) == 1:
            return ModelResponse(result=[AIMessage(content='{"value": "invalid"}')])
        return ModelResponse(result=[AIMessage(content='{"value": 9}')])

    response = await StructuredOutputFormat(Answer).awrap_model_call(
        ModelRequest(model=selected_model(), messages=[saved]), handle
    )
    assert response.structured_response == {"value": 9}
    assert len(calls) == 2
    assert calls[1].tools == []
    assert calls[1].tool_choice is None


async def test_real_tool_calls_are_returned_once_without_format_retries():
    call = AIMessage(
        content="", tool_calls=[{"name": "read_file", "args": {"path": "app.py"}, "id": "read-1"}]
    )
    calls = []

    async def handle(request):
        calls.append(request)
        return ModelResponse(result=[call])

    response = await StructuredOutputFormat(Answer).awrap_model_call(
        ModelRequest(
            model=selected_model(),
            tools=[{"type": "function", "function": {"name": "read_file"}}],
            messages=[HumanMessage(content="Inspect app.py.")],
        ),
        handle,
    )
    assert response.result == [call]
    assert response.structured_response is None
    assert len(calls) == 1


@pytest.mark.parametrize("name,args", [("write_file", {}), ("Answer", {"value": 7})])
async def test_a_stage_without_execution_tools_rejects_an_unsolicited_tool_call(name, args):
    from zeekagent.domain.errors import ServiceError

    calls = []

    async def handle(request):
        calls.append(request)
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[{"name": name, "args": args, "id": "unexpected"}],
                )
            ]
        )

    with pytest.raises(ServiceError) as failure:
        await StructuredOutputFormat(Answer).awrap_model_call(
            ModelRequest(model=selected_model(), messages=[HumanMessage(content="Classify only.")]),
            handle,
        )
    assert failure.value.details["reason"] == "unexpected_format_tool_call"
    assert len(calls) == 1


async def test_schema_failure_does_not_fall_back_to_an_unvalidated_decision():
    calls = []

    async def handle(request):
        calls.append(request)
        return ModelResponse(result=[AIMessage(content="Cannot classify.")])

    from zeekagent.domain.errors import ServiceError

    with pytest.raises(ServiceError) as failure:
        await StructuredOutputFormat(Answer).awrap_model_call(
            ModelRequest(model=selected_model(), messages=[HumanMessage(content="Inspect only.")]),
            handle,
        )
    assert failure.value.details["reason"] == "structured_validation_failed"
    assert len(calls) == 3


async def test_json_fallback_returns_the_original_agent_structured_state():
    graph = create_agent(
        selected_model(),
        response_format=AutoStrategy(Answer.model_json_schema()),
        middleware=[StructuredOutputFormat(Answer)],
    )
    result = await graph.ainvoke(
        {"messages": [HumanMessage(content="Return value seven.")]},
        config={"recursion_limit": 4},
    )
    assert result["structured_response"] == {"value": 7}
    assert json.loads(result["messages"][-1].text) == {"value": 7}


@pytest.mark.parametrize("integration", builtin_integrations().items, ids=lambda item: item.id)
async def test_all_builtins_can_validate_a_final_reply_without_forced_tool_assumptions(integration):
    profile = {"tool_calling": True, "structured_output": False, "reasoning_output": True}
    for protocol in integration.supported_protocols:
        capabilities = provider_capabilities(integration.id, protocol)
        selected = LocalModel(
            responses=[AIMessage(content='{"value": 7}')],
            profile=profile,
            metadata=capabilities.model_metadata(profile),
        )
        graph = create_agent(
            selected,
            response_format=AutoStrategy(Answer.model_json_schema()),
            middleware=[StructuredOutputFormat(Answer)],
        )
        response = await graph.ainvoke(
            {"messages": [HumanMessage(content="Return value seven without file changes.")]},
            config={"recursion_limit": 4},
        )
        assert response["structured_response"] == {"value": 7}


async def test_permission_failure_is_never_retried_as_a_format_problem():
    from zeekagent.domain.errors import ErrorCode, ServiceError

    calls = []

    async def handle(request):
        calls.append(request)
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Permission revoked.", 403)

    with pytest.raises(ServiceError, match="Permission revoked"):
        await StructuredOutputFormat(Answer).awrap_model_call(
            ModelRequest(model=selected_model(), messages=[HumanMessage(content="Inspect only.")]),
            handle,
        )
    assert len(calls) == 1


async def test_native_schema_for_thinking_anthropic_does_not_force_a_report_tool():
    from langchain.agents.structured_output import ProviderStrategy

    profile = {"tool_calling": True, "structured_output": True, "reasoning_output": True}
    selected = LocalModel(
        responses=[AIMessage(content='{"value":7}')],
        profile=profile,
        metadata=provider_capabilities("chatanthropic", "anthropic_messages").model_metadata(
            profile
        ),
    )

    async def handle(request):
        assert isinstance(request.response_format, ProviderStrategy)
        return ModelResponse(
            result=[AIMessage(content='{"value":7}')], structured_response={"value": 7}
        )

    result = await StructuredOutputFormat(Answer, prefer_tool=True).awrap_model_call(
        ModelRequest(model=selected, messages=[HumanMessage(content="Return seven.")]),
        handle,
    )
    assert result.structured_response == {"value": 7}
