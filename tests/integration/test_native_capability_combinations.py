"""Real SDK workers honor thinking restrictions, error details, and revoked authorization."""

import json

import httpx2
import pytest
from langchain.agents import create_agent
from langchain.agents.structured_output import AutoStrategy
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from tests.integration.test_models import chat_stream
from tests.integration.test_models import credentials as credentials
from tests.integration.test_sdk_models import sdk_runtime as sdk_runtime
from tests.integration.test_sdk_models import selected_runtime
from tests.runtime.test_file_tools import tool_stream
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.structured_output import (
    StructuredOutputFormat,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.adapters.models.internal.integrations.provider_failures import (
    provider_failure_diagnostic,
)
from zeekagent.domain.errors import ErrorCode, ServiceError


class Answer(BaseModel):
    value: int


def stream(text):
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=text)


async def test_thinking_sdk_uses_json_with_local_schema_validation(credentials, sdk_runtime):
    root, reference = sdk_runtime
    sent = []

    def respond(request):
        body = json.loads(request.content)
        sent.append(body)
        assert body.get("tool_choice") in {None, "auto", "none"}
        assert body["reasoning_effort"] == "high"
        assert body["response_format"] == {"type": "json_object"}
        return stream(chat_stream().replace('"Hello"', json.dumps('{"value":7}')))

    async def authorize(binding):
        pass

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference)) as model:
        graph = create_agent(
            model, response_format=AutoStrategy(Answer), middleware=[StructuredOutputFormat(Answer)]
        )
        result = await graph.ainvoke(
            {"messages": [HumanMessage(content="Return value seven.")]},
            config={"recursion_limit": 4},
        )
    assert result["structured_response"] == {"value": 7}
    assert len(sent) == 1


async def test_native_error_preserves_safe_parameter_and_status(credentials, sdk_runtime):
    root, reference = sdk_runtime

    async def authorize(binding):
        pass

    def respond(request):
        return httpx2.Response(
            400,
            json={
                "error": {
                    "message": (
                        "Thinking mode does not support this tool_choice. "
                        "Private prompt sk-private."
                    ),
                    "type": "invalid_request_error",
                    "param": "tool_choice",
                }
            },
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference)) as model:
        with pytest.raises(Exception) as failure:
            await model.ainvoke([HumanMessage(content="Inspect only.")])
    diagnostic = provider_failure_diagnostic(failure.value)
    assert diagnostic.details == {
        "http_status": 400,
        "parameter": "tool_choice",
        "reason": "unsupported_tool_choice",
    }
    assert "sk-private" not in str(diagnostic)
    assert "Private prompt" not in str(diagnostic)


async def test_format_retry_rechecks_authorization_before_more_model_io(credentials, sdk_runtime):
    root, reference = sdk_runtime
    revoked = False
    sent = []

    async def authorize(binding):
        if revoked:
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "Permission revoked.", 403)

    def respond(request):
        nonlocal revoked
        sent.append(request)
        revoked = True
        return stream(chat_stream())

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference)) as model:
        graph = create_agent(
            model, response_format=AutoStrategy(Answer), middleware=[StructuredOutputFormat(Answer)]
        )
        with pytest.raises(ServiceError, match="Permission revoked"):
            await graph.ainvoke(
                {"messages": [HumanMessage(content="Inspect only.")]}, config={"recursion_limit": 4}
            )
    assert len(sent) == 1


async def test_real_sdk_tool_continuation_replays_saved_reasoning(credentials, sdk_runtime):
    root, reference = sdk_runtime
    sent = []

    def double(value: int) -> int:
        """Return twice the input without external effects."""
        return value * 2

    def respond(request):
        body = json.loads(request.content)
        sent.append(body)
        if len(sent) == 1:
            text = tool_stream([("double", {"value": 6})])
            lines = text.splitlines()
            for index, line in enumerate(lines):
                if line.startswith("data: ") and line[6:] != "[DONE]":
                    frame = json.loads(line[6:])
                    if frame.get("choices"):
                        frame["choices"][0]["delta"]["reasoning_content"] = "Actual reasoning"
                        lines[index] = "data: " + json.dumps(frame)
                        break
            return stream("\n".join(lines) + "\n\n")
        assistant = next(item for item in body["messages"] if item["role"] == "assistant")
        assert assistant["reasoning_content"] == "Actual reasoning"
        assert next(item for item in body["messages"] if item["role"] == "tool")["content"] == "12"
        return stream(chat_stream())

    async def authorize(binding):
        pass

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference)) as model:
        result = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content="Double six.")]}
        )
    assert result["messages"][-1].text == "Hello"
    assert len(sent) == 2
