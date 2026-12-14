"""Vertex native inference keeps project scope, signatures, and actual usage."""

import asyncio
import json

import httpx2
import pytest
from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import anthropic_stream, event, key_reference
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.contracts.internal.configuration.provider_identity import activation_digest

pytestmark = pytest.mark.parametrize(
    "common_sdk", ["chatvertexai", "chatanthropicvertex"], indirect=True
)


def vertex_response(identifier, text="Hello", tool=False, usage=None):
    if identifier == "chatvertexai":
        parts = (
            [{"functionCall": {"name": "double", "args": {"value": 6}}, "thoughtSignature": "c2ln"}]
            if tool
            else [{"text": text}]
        )
        raw = {
            "responseId": "vertex-response",
            "candidates": [
                {"index": 0, "content": {"role": "model", "parts": parts}, "finishReason": "STOP"}
            ],
            "usageMetadata": {
                "promptTokenCount": 4,
                "candidatesTokenCount": 1,
                "totalTokenCount": 5,
            }
            if usage is None
            else usage,
        }
        stream = event(raw)
    elif tool:
        stream = event(
            {
                "type": "message_start",
                "message": {
                    "id": "vertex-response",
                    "type": "message",
                    "role": "assistant",
                    "model": "test-model",
                    "content": [],
                    "usage": {"input_tokens": 4, "output_tokens": 0},
                },
            }
        )
        stream += event(
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {
                    "type": "tool_use",
                    "id": "tool-1",
                    "name": "double",
                    "input": {},
                },
            }
        )
        stream += event(
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "input_json_delta", "partial_json": '{"value":6}'},
            }
        )
        stream += event({"type": "content_block_stop", "index": 0})
        stream += event(
            {
                "type": "message_delta",
                "delta": {"stop_reason": "tool_use"},
                "usage": {"output_tokens": 1},
            }
        )
        stream += event({"type": "message_stop"})
    else:
        stream = anthropic_stream().replace('"Hello"', json.dumps(text))
        if usage is not None:
            lines = []
            for line in stream.splitlines():
                if line.startswith("data: "):
                    raw = json.loads(line[6:])
                    if raw.get("type") == "message_delta":
                        raw["usage"] = usage
                    line = "data: " + json.dumps(raw)
                lines.append(line)
            stream = "\n".join(lines) + "\n"
    if identifier == "chatanthropicvertex":
        events = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith("data: ")]
        stream = "".join(event(value, value["type"]) for value in events)
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)


async def authorize(binding):
    pass


async def test_vertex_native_request_freezes_project_region_and_owned_bearer(
    common_sdk, credentials, monkeypatch
):
    root, identifier, runtime = common_sdk
    key = await key_reference(credentials, monkeypatch)
    selected = selected_sdk(identifier, runtime, key)
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "unselected-project")
    monkeypatch.setenv("ANTHROPIC_VERTEX_PROJECT_ID", "unselected-project")
    sent = []

    def respond(request):
        sent.append(request)
        return vertex_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=40) as model:
        answer = await model.ainvoke(
            [
                HumanMessage(
                    content=[
                        {"type": "text", "text": "Describe"},
                        {
                            "type": "image_url",
                            "image_url": {"url": "https://image.example.test/picture.png"},
                        },
                    ]
                )
            ]
        )
    publisher = "google" if identifier == "chatvertexai" else "anthropic"
    operation = "streamGenerateContent" if identifier == "chatvertexai" else "streamRawPredict"
    assert len(sent) == 1 and sent[0].url.path == (
        f"/v1/projects/test-project/locations/us-central1/publishers/{publisher}"
        f"/models/test-model:{operation}"
    )
    assert sent[0].headers["authorization"] == "Bearer scoped-test-key"
    body = json.loads(sent[0].content)
    assert "https://image.example.test/picture.png" in json.dumps(body)
    if identifier == "chatvertexai":
        assert body["generationConfig"]["maxOutputTokens"] == 128
        assert body["generationConfig"]["thinkingConfig"]["thinkingLevel"] == "HIGH"
        assert sent[0].url.params["alt"] == "sse"
    else:
        assert body["max_tokens"] == 128 and body["output_config"]["effort"] == "high"
        assert body["anthropic_version"] == "vertex-2023-10-16"
    assert answer.text == "Hello" and answer.usage_metadata["total_tokens"] == 5


async def test_vertex_native_tool_loop_preserves_signatures_and_tool_results(
    common_sdk, credentials
):
    root, identifier, runtime = common_sdk
    sent = []

    def double(value: int) -> int:
        """Double a value."""
        return value * 2

    def respond(request):
        sent.append(json.loads(request.content))
        return vertex_response(identifier, tool=len(sent) == 1)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        answer = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content="Double six")]}
        )
    assert answer["messages"][-1].text == "Hello" and len(sent) == 2
    assert any(message.type == "tool" and message.content == "12" for message in answer["messages"])
    if identifier == "chatvertexai":
        parts = [part for item in sent[1]["contents"] for part in item["parts"]]
        assert any(
            part.get("thoughtSignature") == "c2ln" and "functionCall" in part for part in parts
        )
        assert any(part.get("functionResponse", {}).get("name") == "double" for part in parts)
    else:
        assert "tool_result" in json.dumps(sent[1]["messages"]) and "tool-1" in json.dumps(
            sent[1]["messages"]
        )


async def test_vertex_native_structured_response_keeps_schema_and_effort(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    sent = []

    class Answer(BaseModel):
        result: int

    def respond(request):
        sent.append(json.loads(request.content))
        return vertex_response(identifier, text='{"result":7}')

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        answer = await create_agent(model, response_format=ProviderStrategy(Answer)).ainvoke(
            {"messages": [HumanMessage(content="Return seven")]}
        )
    assert answer["structured_response"].result == 7 and len(sent) == 1
    if identifier == "chatvertexai":
        assert sent[0]["generationConfig"]["responseMimeType"] == "application/json"
        assert sent[0]["generationConfig"]["responseSchema"]["required"] == ["result"]
    else:
        assert sent[0]["output_config"]["format"]["schema"]["required"] == ["result"]
        assert sent[0]["output_config"]["effort"] == "high"


async def test_vertex_missing_usage_is_not_reported_as_zero(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: vertex_response(identifier, usage={})),
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello" and answer.usage_metadata is None


async def test_vertex_cancellation_releases_its_owned_http_request(common_sdk, credentials):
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
        await asyncio.wait_for(started.wait(), 30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    await asyncio.wait_for(closed.wait(), 5)


def test_vertex_project_changes_invalidate_workspace_activation(common_sdk):
    _, identifier, runtime = common_sdk
    original = selected_sdk(identifier, runtime).provider
    value = original.model_dump(mode="json")
    value["vertex"]["project"] = "new-project"
    changed = ProviderDefinition.model_validate(value)
    assert activation_digest(original, "workspace") != activation_digest(changed, "workspace")


async def test_vertex_reports_observed_cache_subtotals(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    google = identifier == "chatvertexai"
    usage = (
        {
            "promptTokenCount": 8,
            "cachedContentTokenCount": 2,
            "candidatesTokenCount": 1,
            "thoughtsTokenCount": 2,
            "totalTokenCount": 11,
        }
        if google
        else {"input_tokens": 6, "cache_read_input_tokens": 2, "output_tokens": 3}
    )
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: vertex_response(identifier, usage=usage)),
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        answer = await model.ainvoke("Hello")
    assert answer.usage_metadata["input_token_details"]["cache_read"] == 2
    assert answer.usage_metadata["input_tokens"] == 8
    if google:
        assert answer.usage_metadata["output_token_details"]["reasoning"] == 2


async def test_vertex_authoritative_final_usage_replaces_initial_counts(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    usage = (
        {"promptTokenCount": 6, "candidatesTokenCount": 2, "totalTokenCount": 8}
        if identifier == "chatvertexai"
        else {"input_tokens": 6, "output_tokens": 2}
    )
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: vertex_response(identifier, usage=usage)),
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        answer = await model.ainvoke("Hello")
    assert answer.usage_metadata["input_tokens"] == 6
    assert answer.usage_metadata["output_tokens"] == 2
    assert answer.usage_metadata["total_tokens"] == 8


async def test_vertex_inline_standard_images_preserve_data_and_media_type(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return vertex_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    content = [{"type": "image", "source_type": "base64", "data": "AA==", "mime_type": "image/png"}]
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        answer = await model.ainvoke([HumanMessage(content=content)])
    assert answer.text == "Hello" and len(sent) == 1
    assert "AA==" in json.dumps(sent[0]) and "image/png" in json.dumps(sent[0])


@pytest.mark.parametrize("missing_finish", [False, True])
async def test_vertex_error_or_unfinished_stream_is_not_success(
    common_sdk, credentials, missing_finish
):
    root, identifier, runtime = common_sdk
    if identifier == "chatvertexai":
        stream = event(
            {"candidates": [{"content": {"role": "model", "parts": [{"text": "Partial"}]}}]}
            if missing_finish
            else {"error": {"message": "private detail"}}
        )
    else:
        stream = (
            vertex_response(identifier).text.split("event: message_stop")[0]
            if missing_finish
            else event(
                {"type": "error", "error": {"type": "api_error", "message": "private detail"}},
                "error",
            )
        )
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, text=stream
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, runtime), timeout_seconds=40) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert "private detail" not in str(failure.value)


async def test_vertex_public_thinking_is_a_standard_reasoning_block(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    if identifier == "chatvertexai":
        stream = event(
            {
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"text": "Public explanation", "thought": True},
                                {"text": "Hello"},
                            ],
                        },
                        "finishReason": "STOP",
                    }
                ]
            }
        )
    else:
        values = [
            json.loads(line[6:])
            for line in vertex_response(identifier).text.splitlines()
            if line.startswith("data: ")
        ]
        thought = [
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "thinking", "thinking": "", "signature": ""},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "thinking_delta", "thinking": "Public explanation"},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "signature_delta", "signature": "signed"},
            },
            {"type": "content_block_stop", "index": 0},
        ]
        for value in values:
            if "index" in value:
                value["index"] += 1
        values[1:1] = thought
        stream = "".join(event(value, value["type"]) for value in values)
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, text=stream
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
