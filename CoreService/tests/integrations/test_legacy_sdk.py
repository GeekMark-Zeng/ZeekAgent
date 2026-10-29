"""Actual LangChain 0.3 workers retain valid input and never invent provider replies."""

import json

import httpx2
import pytest
from langchain_core.exceptions import ModelAuthenticationError
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import key_reference
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory

LEGACY = ["chataimlapi", "chatfeatherlessai", "chatduel", "chatnetmind"]


async def authorize(binding):
    pass


@pytest.mark.parametrize("common_sdk", LEGACY, indirect=True)
async def test_legacy_projection_preserves_calls_images_text_and_source_messages(
    common_sdk, credentials
):
    root, identifier, reference = common_sdk
    messages = [
        AIMessage(
            content=[
                {
                    "type": "reasoning",
                    "reasoning": "Earlier public reasoning",
                    "index": "reasoning",
                },
                {"type": "text", "text": "Using the tool.", "index": 0},
                {"type": "tool_call", "name": "double", "args": {"value": 6}, "id": "old-call"},
            ],
            tool_calls=[{"name": "double", "args": {"value": 6}, "id": "old-call"}],
        ),
        ToolMessage(
            content=[{"type": "text", "text": "12", "id": "output-block"}], tool_call_id="old-call"
        ),
        HumanMessage(content=[{"type": "image", "url": "https://images.example.test/graph.png"}]),
    ]
    original = [message.model_dump() for message in messages]
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        answer = await model.ainvoke(messages)
    assert answer.text == "Hello" and len(sent) == 1
    assistant, tool, human = sent[0]["messages"]
    assert assistant["content"] == [{"type": "text", "text": "Using the tool."}]
    assert assistant["tool_calls"][0]["id"] == tool["tool_call_id"] == "old-call"
    assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {"value": 6}
    assert tool["content"] == [{"type": "text", "text": "12"}]
    assert human["content"] == [
        {"type": "image_url", "image_url": {"url": "https://images.example.test/graph.png"}}
    ]
    assert [message.model_dump() for message in messages] == original


@pytest.mark.parametrize("common_sdk", LEGACY, indirect=True)
async def test_unmatched_tool_content_is_not_silently_removed(common_sdk, credentials):
    root, identifier, reference = common_sdk
    sent = []

    def respond(request):
        sent.append(request)
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    message = AIMessage(
        content=[{"type": "tool_call", "name": "double", "args": {"value": 6}, "id": "orphan"}]
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        with pytest.raises(ServiceError) as rejected:
            await model.ainvoke([message])
    assert rejected.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert rejected.value.details["native_error"] == "ValueError"
    assert not sent


@pytest.mark.parametrize("common_sdk", ["chataimlapi"], indirect=True)
async def test_aimlapi_dummy_credential_cannot_trigger_the_sdk_mock_mode(
    common_sdk, credentials, monkeypatch
):
    root, identifier, reference = common_sdk
    credential = await key_reference(credentials, monkeypatch)
    monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", "dummytoken")
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(401, json={"error": {"message": "Rejected test credential."}})

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(
        selected_sdk(identifier, reference, credential), timeout_seconds=30
    ) as model:
        with pytest.raises(ModelAuthenticationError):
            await model.ainvoke("This must reach the provider.")
    assert len(sent) == 1 and sent[0].headers["authorization"] == "Bearer dummytoken"


@pytest.mark.parametrize("common_sdk", ["chatdoubleword"], indirect=True)
async def test_doubleword_uses_realtime_without_usage_options_or_fabricated_counters(
    common_sdk, credentials
):
    root, identifier, reference = common_sdk
    sent = []

    def respond(request):
        sent.append(request)
        response = native_response(identifier)
        text = response.text.replace(
            ', "usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5}', ""
        )
        return httpx2.Response(200, headers=response.headers, text=text)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello" and answer.usage_metadata is None
    assert len(sent) == 1 and sent[0].url.path == "/v1/chat/completions"
    assert "stream_options" not in json.loads(sent[0].content)
