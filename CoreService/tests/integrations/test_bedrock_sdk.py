"""Real Boto event-stream decoding and native Converse model behavior."""

import asyncio
import json
import struct
import zlib

import httpx2
import pytest
from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import key_reference
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.contracts.internal.configuration.provider_identity import activation_digest

pytestmark = pytest.mark.parametrize("common_sdk", ["chatbedrock"], indirect=True)


def frame(kind, value):
    headers = b""
    for key, text in {
        ":message-type": "event",
        ":event-type": kind,
        ":content-type": "application/json",
    }.items():
        key = key.encode()
        text = text.encode()
        headers += struct.pack("!B", len(key)) + key + b"\x07" + struct.pack("!H", len(text)) + text
    payload = json.dumps(value).encode()
    prelude = struct.pack("!II", len(headers) + len(payload) + 16, len(headers))
    data = prelude + struct.pack("!I", zlib.crc32(prelude)) + headers + payload
    return data + struct.pack("!I", zlib.crc32(data))


def bedrock_response(text="Hello", tool=False, usage=None):
    body = frame("messageStart", {"role": "assistant"})
    if tool:
        body += frame(
            "contentBlockStart",
            {
                "contentBlockIndex": 0,
                "start": {"toolUse": {"toolUseId": "tool-1", "name": "double"}},
            },
        )
        body += frame(
            "contentBlockDelta",
            {"contentBlockIndex": 0, "delta": {"toolUse": {"input": '{"value":6}'}}},
        )
    else:
        body += frame("contentBlockDelta", {"contentBlockIndex": 0, "delta": {"text": text}})
    body += frame("contentBlockStop", {"contentBlockIndex": 0})
    body += frame("messageStop", {"stopReason": "tool_use" if tool else "end_turn"})
    body += frame(
        "metadata",
        {
            "usage": {"inputTokens": 4, "outputTokens": 1, "totalTokens": 5}
            if usage is None
            else usage,
            "metrics": {"latencyMs": 10},
        },
    )
    return httpx2.Response(
        200,
        headers={
            "content-type": "application/vnd.amazon.eventstream",
            "x-amzn-requestid": "test-request",
        },
        content=body,
    )


async def authorize(binding):
    pass


async def test_bedrock_native_binary_stream_and_owned_bearer_preserve_input(
    common_sdk, credentials, monkeypatch
):
    root, identifier, runtime = common_sdk
    key = await key_reference(credentials, monkeypatch)
    monkeypatch.setenv("AWS_REGION", "unselected-region")
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "unselected-key")
    sent = []

    def respond(request):
        sent.append(request)
        return bedrock_response()

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    content = [
        {"type": "text", "text": "Describe"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
    ]
    async with factory.open(selected_sdk(identifier, runtime, key), timeout_seconds=40) as model:
        answer = await model.ainvoke([HumanMessage(content=content)])
    assert len(sent) == 1 and sent[0].url.path == "/model/anthropic.claude-test/converse-stream"
    assert sent[0].headers["authorization"] == "Bearer scoped-test-key"
    body = json.loads(sent[0].content)
    assert body["inferenceConfig"]["maxTokens"] == 128
    assert body["additionalModelRequestFields"]["output_config"]["effort"] == "high"
    assert body["messages"][0]["content"][1]["image"]["source"]["bytes"] == "AA=="
    assert answer.text == "Hello" and answer.usage_metadata["total_tokens"] == 5


async def test_bedrock_native_tool_loop_preserves_tool_use_and_results(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    sent = []

    def double(value: int) -> int:
        """Double a value."""
        return value * 2

    def respond(request):
        sent.append(json.loads(request.content))
        return bedrock_response(tool=len(sent) == 1)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        answer = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content="Double six")]}
        )
    assert answer["messages"][-1].text == "Hello" and len(sent) == 2
    assert sent[0]["toolConfig"]["tools"][0]["toolSpec"]["name"] == "double"
    assert "toolResult" in json.dumps(sent[1]["messages"]) and "tool-1" in json.dumps(
        sent[1]["messages"]
    )


async def test_bedrock_native_structured_output_keeps_schema(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    sent = []

    class Answer(BaseModel):
        result: int

    def respond(request):
        sent.append(json.loads(request.content))
        return bedrock_response(text='{"result":7}')

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        answer = await create_agent(model, response_format=ProviderStrategy(Answer)).ainvoke(
            {"messages": [HumanMessage(content="Return seven")]}
        )
    assert answer["structured_response"].result == 7 and len(sent) == 1
    schema = sent[0]["outputConfig"]["textFormat"]["structure"]["jsonSchema"]["schema"]
    assert json.loads(schema)["required"] == ["result"]


async def test_bedrock_reports_observed_cache_subtotals(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    usage = {
        "inputTokens": 10,
        "outputTokens": 3,
        "totalTokens": 18,
        "cacheReadInputTokens": 4,
        "cacheWriteInputTokens": 1,
    }
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: bedrock_response(usage=usage)),
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        answer = await model.ainvoke("Hello")
    assert answer.usage_metadata["input_token_details"] == {"cache_read": 4, "cache_creation": 1}
    assert answer.usage_metadata["input_tokens"] == 15


@pytest.mark.parametrize(
    "usage", [{}, {"inputTokens": 4}, {"inputTokens": 4, "outputTokens": 1, "totalTokens": 9}]
)
async def test_bedrock_missing_or_inconsistent_usage_remains_unknown(
    common_sdk, credentials, usage
):
    root, identifier, runtime = common_sdk
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: bedrock_response(usage=usage)),
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello" and answer.usage_metadata is None


async def test_bedrock_cancel_releases_native_thread_request(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    started, closed = asyncio.Event(), asyncio.Event()

    async def respond(request):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            closed.set()

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        task = asyncio.create_task(model.ainvoke("Hello"))
        await asyncio.wait_for(started.wait(), 25)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    await asyncio.wait_for(closed.wait(), 5)


async def test_bedrock_inference_profile_arn_does_not_trigger_management_lookup(
    common_sdk, credentials
):
    root, identifier, runtime = common_sdk
    selected = selected_sdk(identifier, runtime)
    arn = "arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.anthropic.claude-test"
    selected.profile.name = arn
    selected.model_ref = "test/" + arn
    sent = []

    def respond(request):
        sent.append(request)
        return bedrock_response()

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=40) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello" and len(sent) == 1
    assert sent[0].url.path == "/model/" + arn + "/converse-stream"


async def test_bedrock_public_reasoning_uses_standard_blocks(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    body = frame("messageStart", {"role": "assistant"})
    body += frame(
        "contentBlockDelta",
        {"contentBlockIndex": 0, "delta": {"reasoningContent": {"text": "Public explanation"}}},
    )
    body += frame(
        "contentBlockDelta",
        {"contentBlockIndex": 0, "delta": {"reasoningContent": {"signature": "signed"}}},
    )
    body += frame("contentBlockStop", {"contentBlockIndex": 0})
    body += frame("contentBlockDelta", {"contentBlockIndex": 1, "delta": {"text": "Hello"}})
    body += frame("messageStop", {"stopReason": "end_turn"})
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "application/vnd.amazon.eventstream"}, content=body
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello"
    assert any(
        block.get("type") == "reasoning" and block.get("reasoning") == "Public explanation"
        for block in answer.content_blocks
    )


async def test_bedrock_unfinished_event_stream_is_not_success(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    body = frame("messageStart", {"role": "assistant"}) + frame(
        "contentBlockDelta", {"contentBlockIndex": 0, "delta": {"text": "Partial"}}
    )
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "application/vnd.amazon.eventstream"}, content=body
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        with pytest.raises(ServiceError):
            await model.ainvoke("Hello")


async def test_bedrock_opaque_profile_uses_explicit_base_model_hint(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    selected = selected_sdk(identifier, runtime)
    original = activation_digest(selected.provider, "workspace")
    selected.provider.bedrock.base_model_id = "anthropic.claude-test"
    assert activation_digest(selected.provider, "workspace") != original
    selected.profile.name = (
        "arn:aws:bedrock:us-east-1:123456789012:application-inference-profile/opaque-id"
    )
    selected.model_ref = "test/" + selected.profile.name
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return bedrock_response()

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=40) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello" and len(sent) == 1
    assert sent[0]["additionalModelRequestFields"]["output_config"]["effort"] == "high"
