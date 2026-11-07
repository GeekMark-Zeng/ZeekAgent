"""Real native SDK workers must preserve wire semantics across common providers."""

import asyncio
import json
import os
from pathlib import Path

import httpx2
import pytest
from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy
from langchain_core import exceptions as model_errors
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from tests.integrations.cohere_responses import cohere_response
from tests.integrations.test_models import (
    binding,
    chat_stream,
    event,
    key_reference,
    responses_stream,
)
from tests.integrations.test_models import credentials as credentials
from tests.runtime.test_file_tools import tool_stream
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_discovery import (
    discover_sdk_models,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
    SDKRuntimePlan,
)
from zeekagent.sdk_catalog import CORE_SDK_ADAPTERS, SDK_ADAPTERS

EXPANDED_SDKS = [
    "chathubris",
    "chatopenzoo",
    "chatbrainiall",
    "chatduel",
    "chatnetmind",
    "chatneuralwatt",
    "chatthalam",
    "chatgreennode",
    "chatempiriolabs",
    "chattelnyx",
]

CLIENT_SDKS = ["apertis", "chatamazonnova", "chatsarvam"]

COMMON = tuple(
    identifier
    for identifier in SDK_ADAPTERS
    if identifier
    not in {
        *CORE_SDK_ADAPTERS,
        "chatdeepseek",
        "chatbedrock",
        "chatcontextual",
        "chatrunpod",
        "chatkinetica",
        "chatvertexai",
        "chatanthropicvertex",
        "chatwatsonx",
        "chatapplefoundationmodels",
        "chatkalibr",
        "spendguardchatmodel",
        "chatocigenerativeai",
        "chatocimodeldeployment",
    }
)


@pytest.fixture(params=COMMON)
def common_sdk(request):
    directory = os.environ.get("ZEEK_TEST_SDK_DATA")
    if not directory:
        pytest.skip("Set ZEEK_TEST_SDK_DATA to explicitly installed native SDK test environments.")
    identifier = request.param
    plan = SDKRuntimePlan.model_validate_json(
        (
            Path(__file__).parents[2]
            / "src/data/sdk-runtime-locks"
            / f"{identifier}-win32-amd64.json"
        ).read_bytes()
    )
    SDKEnvironments(Path(directory)).resolve(plan.reference, identifier)
    return Path(directory), identifier, plan.reference


def selected_sdk(identifier, reference, credential_ref=None):
    selected = binding("openai_chat", credential_ref)
    value = selected.provider.model_dump(mode="json")
    value.update(
        integration_id=identifier,
        sdk_runtime_ref=reference,
        protocol=SDK_ADAPTERS[identifier][2],
    )
    if identifier in {
        "chatgooglegenerativeai",
        "chatollama",
        "chatsarvam",
        "chatwriter",
        "chatcohere",
        "chatgradient",
        "chatkserve",
        "chatxinference",
    }:
        value["base_url"] = "https://model.example.test"
    if identifier == "chatgooglegenerativeai":
        value["model_profiles"][0]["name"] = "gemini-3.1-pro-preview"
    if identifier == "chatfireworks":
        value["base_url"] = "https://model.example.test/inference"
    if identifier == "chatclovax":
        value["base_url"] = "https://model.example.test/v1/openai"
    if identifier == "chatupstage":
        value["base_url"] = "https://model.example.test/v1/solar"
    if identifier == "chatperplexity":
        value.update(protocol="openai_responses", base_url="https://model.example.test")
        value["model_profiles"][0]["name"] = "openai/gpt-5"
    value["model_profiles"][0].update(reasoning=True, reasoning_effort="high")
    if identifier == "chatcloudflareworkersai":
        value.update(
            cloudflare={"account_id": "a" * 32}, base_url="https://model.example.test/client/v4"
        )
    if identifier == "chatabso":
        value["abso"] = {"fast_model": "fast-test", "slow_model": "slow-test"}
    if identifier == "chatcohere":
        value["model_profiles"][0]["reasoning_effort"] = "enabled"
    if identifier in {"chatvertexai", "chatanthropicvertex"}:
        value["vertex"] = {"project": "test-project", "location": "us-central1"}
        value["base_url"] = "https://model.example.test"
    if identifier == "chatbedrock":
        value["bedrock"] = {"region": "us-east-1"}
        value["base_url"] = "https://model.example.test"
        value["model_profiles"][0]["name"] = "anthropic.claude-test"
    if identifier == "chatwatsonx":
        value["base_url"] = "https://model.example.test"
        value["watsonx"] = {
            "api_version": "2024-10-08",
            "project_id": "test-project",
            "auth_mode": "bearer",
        }
    if identifier in {"chatocigenerativeai", "chatocimodeldeployment"}:
        value["base_url"] = "https://model.example.test"
        value["oci"] = {"compartment_id": "ocid1.compartment.test", "dialect": "generic"}
    selected.provider = ProviderDefinition.model_validate(value)
    selected.profile = selected.provider.model_profiles[0]
    selected.model_ref = "test/" + selected.profile.name
    return selected


def native_response(identifier, text="Hello", tool=False):
    if identifier == "chatabso":
        message = {"role": "assistant", "content": text}
        if tool:
            message.update(
                content=None,
                tool_calls=[
                    {
                        "id": "call_native",
                        "type": "function",
                        "function": {"name": "double", "arguments": '{"value":6}'},
                    }
                ],
            )
        return httpx2.Response(
            200,
            json={
                "id": "abso_reply",
                "choices": [
                    {
                        "index": 0,
                        "message": message,
                        "finish_reason": "tool_calls" if tool else "stop",
                    }
                ],
                "usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5},
            },
        )
    if identifier == "chatcohere":
        return cohere_response(text, tool=tool)
    if identifier == "chatperplexity":
        if tool:
            call = {
                "type": "function_call",
                "id": "function_native",
                "call_id": "call_native",
                "name": "double",
                "arguments": '{"value":6}',
                "status": "completed",
            }
            stream = event({"type": "response.output_item.done", "output_index": 0, "item": call})
            stream += event(
                {
                    "type": "response.completed",
                    "response": {
                        "id": "resp_native",
                        "object": "response",
                        "status": "completed",
                        "output": [call],
                        "usage": {"input_tokens": 4, "output_tokens": 1, "total_tokens": 5},
                    },
                }
            )
        else:
            stream = responses_stream().replace('"Hello"', json.dumps(text))
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)
    if identifier == "chatgroq" and not tool:
        stream = (
            chat_stream()
            .replace('"Hello"', json.dumps(text))
            .replace(
                '"finish_reason": "stop"}]',
                '"finish_reason": "stop"}], "x_groq": {"usage": '
                '{"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5}}',
            )
        )
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)
    if identifier == "chatgooglegenerativeai":
        parts = (
            [{"functionCall": {"name": "double", "args": {"value": 6}}}]
            if tool
            else [{"text": text}]
        )
        data = {
            "candidates": [
                {"index": 0, "content": {"role": "model", "parts": parts}, "finishReason": "STOP"}
            ],
            "usageMetadata": {
                "promptTokenCount": 4,
                "candidatesTokenCount": 1,
                "totalTokenCount": 5,
            },
        }
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=event(data))
    if identifier == "chatollama":
        message = {"role": "assistant", "content": text if not tool else ""}
        if tool:
            message["tool_calls"] = [{"function": {"name": "double", "arguments": {"value": 6}}}]
        data = {
            "model": "test-model",
            "created_at": "2026-09-13T00:00:00Z",
            "message": message,
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 4,
            "eval_count": 1,
        }
        return httpx2.Response(
            200, headers={"content-type": "application/x-ndjson"}, text=json.dumps(data) + "\n"
        )
    stream = (
        tool_stream([("double", {"value": 6})])
        if tool
        else chat_stream().replace('"Hello"', json.dumps(text))
    )
    if identifier == "chatmistralai":
        stream = stream.replace(
            '"choices": []',
            '"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]',
        )
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)


async def test_native_worker_sends_images_effort_limits_and_owner_credentials(
    common_sdk, credentials, monkeypatch
):
    root, identifier, reference = common_sdk
    credential = await key_reference(credentials, monkeypatch)
    selected = selected_sdk(identifier, reference, credential)
    sent = []

    async def authorize(binding):
        assert binding.provider.integration_id == identifier

    def respond(request):
        sent.append(request)
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=30) as model:
        answer = await model.ainvoke(
            [
                HumanMessage(
                    content=[
                        {"type": "text", "text": "Describe this image."},
                        {"type": "image", "base64": "AA==", "mime_type": "image/png"},
                    ]
                )
            ]
        )
    assert answer.text == "Hello"
    assert answer.usage_metadata["total_tokens"] == 5
    assert len(sent) == 1
    body = json.loads(sent[0].content)
    assert "AA==" in json.dumps(body)
    assert "scoped-test-key" not in json.dumps(body)
    if identifier in EXPANDED_SDKS + CLIENT_SDKS:
        assert body["model"] == selected.profile.name
    if identifier == "chatthalam":
        assert sent[0].headers["x-thalam-provider-sdk"] == "langchain-thalam"
    if identifier in {
        "chatcerebras",
        "chatnebius",
        "chatsambanova",
        "chatupstage",
        "chatmistralai",
        "chatbaseten",
        "chatclovax",
        "chatnvidia",
        "chataimlapi",
        "chatcrusoe",
        "chatfeatherlessai",
        "chatdoubleword",
        *EXPANDED_SDKS,
        *CLIENT_SDKS,
        "modelscopechatendpoint",
        "chatinterfaze",
        "chatwriter",
        "chatyutorinavigator",
        "chathuggingface",
        "chatlitellm",
        "chatcohere",
    }:
        content = next(item["content"] for item in body["messages"] if item["role"] == "user")
        assert content == [
            {"type": "text", "text": "Describe this image."},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
        ]
        assert body.get("max_completion_tokens", body.get("max_tokens")) == 128
        if identifier not in {"chatmistralai", "chatdoubleword", "chatsarvam", "chatcohere"}:
            assert body["stream_options"]["include_usage"] is True
        assert body["stream"] is True
        assert not {
            "use_responses_api",
            "http_async_client",
            "profile",
            "output_version",
        }.intersection(body)
        assert sent[0].url.path == (
            "/v2/chat"
            if identifier == "chatcohere"
            else "/v1/chat"
            if identifier == "chatwriter"
            else "/v1/solar/chat/completions"
            if identifier == "chatupstage"
            else "/v1/openai/chat/completions"
            if identifier == "chatclovax"
            else "/v1/chat/completions"
        )
    if identifier == "chatgooglegenerativeai":
        assert sent[0].headers["x-goog-api-key"] == "scoped-test-key"
        assert "authorization" not in sent[0].headers
        assert sent[0].url.path == "/v1beta/models/gemini-3.1-pro-preview:streamGenerateContent"
        assert body["generationConfig"]["thinkingConfig"] == {"thinking_level": "HIGH"}
        assert body["generationConfig"]["maxOutputTokens"] == 128
    elif identifier == "chatsarvam":
        assert sent[0].headers["api-subscription-key"] == "scoped-test-key"
        assert "authorization" not in sent[0].headers
        assert body["reasoning_effort"] == "high"
    else:
        assert sent[0].headers["authorization"] == (
            "scoped-test-key" if identifier == "chatseekrflow" else "Bearer scoped-test-key"
        )
        if identifier == "chatollama":
            assert sent[0].url.path == "/api/chat"
            assert body["think"] == "high"
            assert body["options"]["num_predict"] == 128
            assert body["options"]["num_ctx"] == selected.profile.input_token_limit + 128
        elif identifier == "chatcohere":
            assert body["thinking"] == {"type": "enabled"}
        elif identifier == "chatopenrouter":
            assert body["reasoning"]["effort"] == "high"
        else:
            assert body["reasoning_effort"] == "high"
        if identifier == "chatperplexity":
            assert sent[0].url.path == "/v1/responses"
            assert body["max_output_tokens"] == 128
            content = next(item["content"] for item in body["input"] if item["role"] == "user")
            assert content == [
                {"type": "input_text", "text": "Describe this image."},
                {"type": "input_image", "image_url": "data:image/png;base64,AA=="},
            ]


async def test_native_sdk_tool_result_returns_to_the_same_agent_loop(common_sdk, credentials):
    root, identifier, reference = common_sdk
    sent = []

    async def authorize(binding):
        pass

    def double(value: int) -> int:
        """Double the supplied value."""
        return value * 2

    def respond(request):
        sent.append(json.loads(request.content))
        return native_response(identifier, tool=len(sent) == 1)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        result = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content="Double six.")]}
        )
    assert result["messages"][-1].text == "Hello"
    assert len(sent) == 2
    assert "double" in json.dumps(sent[0]["tools"])
    assert any(message.type == "tool" and message.content == "12" for message in result["messages"])
    assert "12" in json.dumps(sent[1])
    if identifier == "chatperplexity":
        call = next(item for item in sent[1]["input"] if item.get("type") == "function_call")
        output = next(
            item for item in sent[1]["input"] if item.get("type") == "function_call_output"
        )
        assert call["name"] == "double" and json.loads(call["arguments"]) == {"value": 6}
        assert output["call_id"] == call["call_id"] == "call_native"
        assert output["output"] == "12"
    elif identifier in {
        "chatsambanova",
        "chatmistralai",
        "chatnvidia",
        "chataimlapi",
        "chatcrusoe",
        "chatfeatherlessai",
        "chatdoubleword",
        *EXPANDED_SDKS,
        *CLIENT_SDKS,
        "modelscopechatendpoint",
        "chatinterfaze",
        "chatwriter",
        "chatyutorinavigator",
        "chathuggingface",
        "chatlitellm",
        "chatcohere",
    }:
        assistant = next(item for item in sent[1]["messages"] if item.get("tool_calls"))
        output = next(item for item in sent[1]["messages"] if item["role"] == "tool")
        assert assistant["tool_calls"][0]["function"]["name"] == "double"
        assert output["tool_call_id"] == assistant["tool_calls"][0]["id"]
        assert "12" in str(output["content"])
        if identifier == "chatmistralai":
            assert len(output["tool_call_id"]) == 9 and output["tool_call_id"].isalnum()


async def test_native_sdk_uses_its_schema_binding_for_structured_agent_output(
    common_sdk, credentials
):
    root, identifier, reference = common_sdk
    sent = []

    class Answer(BaseModel):
        result: int

    async def authorize(binding):
        pass

    def respond(request):
        sent.append(json.loads(request.content))
        if identifier == "chatgroq":
            assert sent[-1]["stream"] is False
            return httpx2.Response(
                200,
                json={
                    "id": "completion",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "test-model",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": '{"result":7}'},
                        }
                    ],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5},
                },
            )
        return native_response(identifier, text='{"result":7}')

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        result = await create_agent(model, response_format=ProviderStrategy(Answer)).ainvoke(
            {"messages": [HumanMessage(content="Return seven.")]}
        )
    assert result["structured_response"].result == 7
    assert len(sent) == 1
    if identifier == "chatgooglegenerativeai":
        assert sent[0]["generationConfig"]["responseMimeType"] == "application/json"
        assert sent[0]["generationConfig"]["responseJsonSchema"]["required"] == ["result"]
    elif identifier == "chatollama":
        assert sent[0]["format"]["required"] == ["result"]
    elif identifier == "chatcohere":
        assert sent[0]["response_format"]["type"] == "json_object"
        assert sent[0]["response_format"]["schema"]["required"] == ["result"]
    elif identifier == "chathuggingface":
        assert sent[0]["response_format"]["type"] == "json_object"
        assert sent[0]["response_format"]["value"]["required"] == ["result"]
    else:
        assert sent[0]["response_format"]["json_schema"]["schema"]["required"] == ["result"]
    if identifier == "chatnvidia":
        assert "strict" not in sent[0]


async def test_revoked_sdk_target_is_rejected_before_process_or_http(common_sdk, credentials):
    root, identifier, reference = common_sdk
    sent = []

    async def authorize(binding):
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Target revoked.", 403)

    def respond(request):
        sent.append(request)
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert failure.value.code == ErrorCode.PERMISSION_DENIED
    assert not sent


@pytest.mark.parametrize("common_sdk", ["chatgooglegenerativeai", "chatollama"], indirect=True)
async def test_native_discovery_uses_read_only_sdk_listing_without_chat(common_sdk, credentials):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.provider.model_profiles = []
    sent = []

    async def authorize():
        pass

    def respond(request):
        sent.append(request)
        if identifier == "chatgooglegenerativeai":
            assert request.method == "GET" and request.url.path == "/v1beta/models"
            if len(sent) == 1:
                return httpx2.Response(
                    200,
                    json={
                        "models": [
                            {
                                "name": "models/first",
                                "displayName": "First",
                                "inputTokenLimit": 1000,
                                "outputTokenLimit": 400,
                                "thinking": True,
                            }
                        ],
                        "nextPageToken": "page-two",
                    },
                )
            assert request.url.params["pageToken"] == "page-two"
            return httpx2.Response(200, json={"models": [{"name": "models/second"}]})
        assert request.method == "GET" and request.url.path == "/api/tags"
        return httpx2.Response(200, json={"models": [{"model": "local:latest", "size": 1024}]})

    async with provider_clients(
        selected.provider,
        None,
        credentials,
        authorize,
        transport=httpx2.MockTransport(respond),
        discovery=True,
    ) as clients:
        models = await discover_sdk_models(selected.provider, root, clients.http, authorize, 30)
    if identifier == "chatgooglegenerativeai":
        assert list(models) == ["models/first", "models/second"]
        assert models["models/first"].max_input_tokens == 1000
        assert models["models/first"].max_output_tokens == 400
        assert models["models/first"].reasoning is True
        assert models["models/second"].max_input_tokens is None
        assert models["models/second"].reasoning is None
    else:
        assert list(models) == ["local:latest"]
    assert all(model.vision is None and model.tool_calling is None for model in models.values())


async def test_native_sdk_cancellation_closes_brokered_stream(common_sdk, credentials):
    root, identifier, reference = common_sdk
    started = asyncio.Event()
    closed = asyncio.Event()

    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            started.set()
            await asyncio.Event().wait()
            yield b"unreachable"

        async def aclose(self):
            closed.set()

    async def authorize(binding):
        pass

    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: httpx2.Response(200, stream=Stream())),
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        task = asyncio.create_task(model.ainvoke("Hello"))
        await asyncio.wait_for(started.wait(), 20)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    await asyncio.wait_for(closed.wait(), 5)


async def test_native_rate_limit_is_retryable_without_hidden_worker_retries(
    common_sdk, credentials
):
    root, identifier, reference = common_sdk
    sent = []

    async def authorize(binding):
        pass

    def respond(request):
        sent.append(request)
        body = {
            "error": {
                "code": 429,
                "message": "Test quota exhausted.",
                "status": "RESOURCE_EXHAUSTED",
                "type": "rate_limit_error",
            }
        }
        if identifier == "chatollama":
            body = {"error": "Test quota exhausted."}
        return httpx2.Response(429, json=body)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        with pytest.raises(ModelRateLimitError):
            await model.ainvoke("Hello")
    assert len(sent) == 1


@pytest.mark.parametrize(
    "common_sdk",
    [
        "chatgroq",
        "chatmistralai",
        "chatnvidia",
        "modelscopechatendpoint",
        "chatinterfaze",
        "chatwriter",
        "chatyutorinavigator",
        "chathuggingface",
        "chatlitellm",
        "chatcohere",
        "chatai21",
        "chatpipeshift",
        "chatcloudflareworkersai",
        "chatgradient",
        "chatalephantai",
        "chatparallel",
        "chatkserve",
        "chatpredictionguard",
        "chatxinference",
        "chatdiffbot",
        "chatseekrflow",
        "azureaichatcompletionsmodel",
        "chatdatabricks",
        "chatabso",
        "chatbedrock",
        "chatrunpod",
        "chatkinetica",
        "chatvertexai",
        "chatanthropicvertex",
    ],
    indirect=True,
)
@pytest.mark.parametrize(
    "status,kind",
    [
        (400, "ModelInvalidRequestError"),
        (401, "ModelAuthenticationError"),
        (403, "ModelPermissionDeniedError"),
        (404, "ModelNotFoundError"),
        (422, "ModelInvalidRequestError"),
        (500, "ModelAPIError"),
    ],
)
async def test_native_http_errors_keep_their_failure_category(
    common_sdk, credentials, status, kind
):
    root, identifier, reference = common_sdk
    sent = []

    async def authorize(binding):
        pass

    def respond(request):
        sent.append(request)
        return httpx2.Response(status, json={"error": {"message": "Test rejection."}})

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        with pytest.raises(getattr(model_errors, kind)) as failure:
            await model.ainvoke("Hello")
    assert type(failure.value).__name__ == kind
    assert len(sent) == 1


async def test_native_public_reasoning_is_preserved_in_model_messages(common_sdk, credentials):
    root, identifier, reference = common_sdk

    async def authorize(binding):
        pass

    def respond(request):
        if identifier == "chatcohere":
            return cohere_response(reasoning="Public reasoning")
        response = native_response(identifier)
        text = response.text
        if identifier == "chatabso":
            raw = response.json()
            raw["choices"][0]["message"]["reasoning_content"] = "Public reasoning"
            return httpx2.Response(200, json=raw)
        if identifier == "chatgooglegenerativeai":
            text = text.replace(
                '"parts": [', '"parts": [{"text": "Public reasoning", "thought": true}, '
            )
        elif identifier == "chatollama":
            text = text.replace(
                '"content": "Hello"', '"content": "Hello", "thinking": "Public reasoning"'
            )
        elif identifier in {
            "chatopenrouter",
            "chatgroq",
            "chattogether",
            "chatcerebras",
            "chatsambanova",
        }:
            text = text.replace(
                '"content": "Hello"', '"content": "Hello", "reasoning": "Public reasoning"'
            )
        elif identifier == "chatmistralai":
            text = text.replace(
                '"content": "Hello"',
                '"content": [{"type": "thinking", "thinking": '
                '[{"type": "text", "text": "Public reasoning"}]}, '
                '{"type": "text", "text": "Hello"}]',
            )
        elif identifier == "chatperplexity":
            text = text.replace(
                '"output": [', '"reasoning_steps": [{"text": "Public reasoning"}], "output": ['
            )
        elif identifier == "chatinterfaze":
            text = text.replace('"choices": [', '"reasoning": "Public reasoning", "choices": [', 1)
        else:
            text = text.replace(
                '"content": "Hello"', '"content": "Hello", "reasoning_content": "Public reasoning"'
            )
        return httpx2.Response(
            200, headers={"content-type": response.headers["content-type"]}, text=text
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello"
    assert "Public reasoning" in json.dumps(answer.model_dump())
    if identifier in {
        "chatfireworks",
        "chattogether",
        "chatperplexity",
        "chatcerebras",
        "chatnebius",
        "chatsambanova",
        "chatupstage",
        "chatmistralai",
        "chatbaseten",
        "chatclovax",
        "chatnvidia",
        "chataimlapi",
        "chatcrusoe",
        "chatfeatherlessai",
        "chatdoubleword",
        *EXPANDED_SDKS,
        *CLIENT_SDKS,
        "chatinterfaze",
        "chatwriter",
        "chatyutorinavigator",
        "chathuggingface",
        "chatlitellm",
        "chatcohere",
        "chatai21",
        "chatpipeshift",
    }:
        assert any(
            block.get("type") == "reasoning" and "Public reasoning" in block.get("reasoning", "")
            for block in answer.content_blocks
        )

    if identifier == "chatempiriolabs":
        assert [
            block["reasoning"] for block in answer.content_blocks if block["type"] == "reasoning"
        ] == ["Public reasoning"]


async def test_managed_strategy_validates_final_output_for_each_native_sdk(common_sdk, credentials):
    from langchain.agents.structured_output import AutoStrategy

    from zeekagent.modules.execution.internal.runtime.structured_output import (
        StructuredOutputFormat,
    )

    root, identifier, reference = common_sdk
    sent = []

    class ManagedAnswer(BaseModel):
        result: int

    async def authorize(binding):
        pass

    def respond(request):
        payload = json.loads(request.content)
        sent.append(payload)
        if identifier == "chatgroq" and payload.get("stream") is False:
            return httpx2.Response(
                200,
                json={
                    "id": "completion",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "test-model",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": '{"result":7}'},
                        }
                    ],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5},
                },
            )
        return native_response(identifier, text='{"result":7}')

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        graph = create_agent(
            model,
            response_format=AutoStrategy(ManagedAnswer.model_json_schema()),
            middleware=[StructuredOutputFormat(ManagedAnswer)],
        )
        result = await graph.ainvoke(
            {"messages": [HumanMessage(content="Return result seven.")]},
            config={"recursion_limit": 4},
        )
    actual = result["structured_response"]
    assert (actual.result if isinstance(actual, ManagedAnswer) else actual["result"]) == 7
    assert len(sent) == 1
