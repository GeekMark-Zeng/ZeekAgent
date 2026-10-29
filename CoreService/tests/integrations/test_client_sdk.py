"""Distinct SDK clients retain scoped credentials, identities, and version boundaries."""

import json
from pathlib import Path

import httpx2
import pytest
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import event, key_reference
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKRuntimePlan,
)


async def authorize(*args):
    pass


async def test_sarvam_credentials_rotate_without_bearer_or_sdk_header_fallback(
    credentials, monkeypatch
):
    reference = await key_reference(credentials, monkeypatch)
    selected = selected_sdk("chatsarvam", "sdk_" + "a" * 64, reference)
    sent = []

    def respond(request):
        sent.append(dict(request.headers))
        return httpx2.Response(200, json={"data": []})

    async with provider_clients(
        selected.provider, None, credentials, authorize, transport=httpx2.MockTransport(respond)
    ) as clients:
        for secret in ["first-scoped-key", "second-scoped-key"]:
            monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", secret)
            await clients.http.post(
                selected.provider.base_url + "/v1/chat/completions",
                headers={"api-subscription-key": "sdk-placeholder", "Authorization": "ambient"},
                json={},
            )
    assert [item["api-subscription-key"] for item in sent] == [
        "first-scoped-key",
        "second-scoped-key",
    ]
    assert all("authorization" not in item for item in sent)


@pytest.mark.parametrize(
    "identifier,package",
    [
        ("apertis", "langchain-apertis"),
        ("apertis", "apertis"),
        ("chatsarvam", "langchain-sarvamcloud"),
        ("chatsarvam", "sarvamai"),
        ("chatwriter", "langchain-writer"),
        ("chatwriter", "writer-sdk"),
        ("chathuggingface", "langchain-huggingface"),
        ("chathuggingface", "huggingface-hub"),
        ("chatlitellm", "langchain-litellm"),
        ("chatlitellm", "litellm"),
        ("chatlitellm", "openai"),
        ("chatcohere", "langchain-cohere"),
        ("chatcohere", "cohere"),
        ("chatparallel", "langchain-openai"),
        ("chatparallel", "openai"),
        ("chatkserve", "langchain-openai"),
        ("chatpredictionguard", "predictionguard"),
        ("chatpredictionguard", "langchain-openai"),
        ("chatpredictionguard", "openai"),
        ("chatxinference", "xinference-client"),
        ("chatxinference", "langchain-openai"),
        ("chatdiffbot", "diffbot-python"),
        ("chatdiffbot", "langchain-openai"),
        ("chatseekrflow", "seekrai"),
        ("chatseekrflow", "langchain-openai"),
        ("azureaichatcompletionsmodel", "openai"),
        ("azureaichatcompletionsmodel", "azure-core"),
        ("azureaichatcompletionsmodel", "langchain-openai"),
        ("chatdatabricks", "langchain-openai"),
        ("chatdatabricks", "openai"),
        ("chatabso", "langchain-openai"),
        ("chatrunpod", "langchain-openai"),
        ("chatkinetica", "langchain-openai"),
        ("chatkinetica", "gpudb"),
        ("chatvertexai", "google-cloud-aiplatform"),
        ("chatvertexai", "httpx-sse"),
        ("chatanthropicvertex", "anthropic"),
        ("chatbedrock", "boto3"),
        ("chatbedrock", "botocore"),
        ("chatbedrock", "langchain-core"),
        ("chatcontextual", "langchain-openai"),
        ("chatcontextual", "contextual-client"),
        ("chatgradient", "pydo"),
        ("chatgradient", "azure-core"),
        ("chatgradient", "langchain-openai"),
        ("chatcloudflareworkersai", "langchain-cloudflare"),
        ("chatcloudflareworkersai", "langchain-openai"),
        ("chatpipeshift", "openai"),
        ("chatpipeshift", "langchain-openai"),
        ("chatai21", "ai21"),
        ("chatai21", "langchain-openai"),
    ],
)
def test_client_plan_rejects_unreviewed_model_or_transport_versions(identifier, package):
    path = Path(__file__).parents[2] / f"src/data/sdk-runtime-locks/{identifier}-win32-amd64.json"
    value = SDKRuntimePlan.model_validate_json(path.read_bytes()).model_dump(mode="json")
    next(item for item in value["requirements"]["packages"] if item["name"] == package)[
        "version"
    ] = "99.0.0"
    with pytest.raises(ValidationError):
        SDKRuntimePlan.model_validate(value)


@pytest.mark.parametrize("common_sdk", ["apertis", "chatamazonnova"], indirect=True)
async def test_repeated_stream_model_identity_is_not_concatenated(common_sdk, credentials):
    root, identifier, reference = common_sdk
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: native_response(identifier)),
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        answer = await model.ainvoke("Hello")
    assert answer.response_metadata["model_name"] == "test-model"


@pytest.mark.parametrize(
    "common_sdk",
    ["apertis", "chatamazonnova", "chatsarvam", "chatwriter", "chathuggingface", "chatlitellm"],
    indirect=True,
)
@pytest.mark.parametrize("case", ["partial", "duplicate", "conflicting"])
async def test_usage_requires_one_consistent_complete_provider_record(
    common_sdk, credentials, case
):
    root, identifier, reference = common_sdk

    def respond(request):
        response = native_response(identifier)
        text = response.text
        if case == "partial":
            text = text.replace('"completion_tokens": 1, "total_tokens": 5', '"total_tokens": 5')
        else:
            usage = {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5}
            if case == "conflicting":
                usage.update(completion_tokens=2, total_tokens=6)
            extra = event(
                {
                    "id": "chatcmpl_test",
                    "created": 1,
                    "model": "test-model",
                    "object": "chat.completion.chunk",
                    "choices": [],
                    "usage": usage,
                }
            )
            if case == "conflicting":
                extra += extra.replace('"completion_tokens": 2', '"completion_tokens": 3').replace(
                    '"total_tokens": 6', '"total_tokens": 7'
                )
            text = text.replace("data: [DONE]", extra + "data: [DONE]")
        return httpx2.Response(200, headers=response.headers, text=text)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello"
    if case == "duplicate":
        assert answer.usage_metadata["total_tokens"] == 5
    else:
        assert answer.usage_metadata is None
        assert answer.response_metadata["raw_usage"]
        if case == "conflicting":
            assert len(answer.response_metadata["raw_usage"]) == 2


@pytest.mark.parametrize(
    "common_sdk",
    ["apertis", "chatamazonnova", "chatsarvam", "chatwriter", "chathuggingface", "chatlitellm"],
    indirect=True,
)
async def test_native_client_preserves_fragmented_parallel_tool_calls(common_sdk, credentials):
    root, identifier, reference = common_sdk
    deltas = [
        [
            {
                "index": 0,
                "id": "first",
                "type": "function",
                "function": {"name": "double", "arguments": ""},
            },
            {
                "index": 1,
                "id": "second",
                "type": "function",
                "function": {"name": "double", "arguments": ""},
            },
        ],
        [
            {"index": 0, "function": {"arguments": '{"value":'}},
            {"index": 1, "function": {"arguments": '{"value":'}},
        ],
        [
            {"index": 0, "function": {"arguments": "2}"}},
            {"index": 1, "function": {"arguments": "3}"}},
        ],
    ]

    def respond(request):
        text = "".join(
            event(
                {
                    "id": "chatcmpl_test",
                    "created": 1,
                    "model": "test-model",
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"tool_calls": calls}}],
                }
            )
            for calls in deltas
        )
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=text + "data: [DONE]\n\n"
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        answer = await model.ainvoke("Use the tools.")
    assert [(call["id"], call["name"], call["args"]) for call in answer.tool_calls] == [
        ("first", "double", {"value": 2}),
        ("second", "double", {"value": 3}),
    ]


@pytest.mark.parametrize("common_sdk", ["chatsarvam"], indirect=True)
async def test_sarvam_retains_all_assistant_text_blocks_without_mutating_history(
    common_sdk, credentials
):
    root, identifier, reference = common_sdk
    message = AIMessage(
        content=[{"type": "text", "text": "First."}, {"type": "text", "text": "Second."}]
    )
    original = message.model_dump()
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        await model.ainvoke([message])
    assert sent[0]["messages"][0]["content"] == "First.\nSecond."
    assert message.model_dump() == original


@pytest.mark.parametrize("common_sdk", ["apertis"], indirect=True)
async def test_stream_rejects_conflicting_model_identity(common_sdk, credentials):
    root, identifier, reference = common_sdk

    def respond(request):
        response = native_response(identifier)
        return httpx2.Response(
            200,
            headers=response.headers,
            text=response.text.replace('"model": "test-model"', '"model": "different-model"', 1),
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert failure.value.details["native_error"] == "ValueError"
