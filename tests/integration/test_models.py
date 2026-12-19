"""Exercise native chat protocols without making external network calls."""

import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import ModelRetryMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from zeekagent.adapters.engines.runtime.execution.internal.application.credentials import (
    CredentialService,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.model_selection import (
    ModelBinding,
)
from zeekagent.adapters.models.internal.integrations.models import (
    ModelFactory,
    transient_model_error,
)
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings
from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.credentials import EnvironmentCredentialCreate
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ModelProfile, ProviderDefinition


@pytest.fixture
async def credentials(tmp_path: Path) -> AsyncIterator[CredentialService]:
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    assert connections.business is not None
    try:
        yield CredentialService(connections.business)
    finally:
        await connections.close()


def binding(protocol, credential_ref=None):
    profile = ModelProfile(
        name="test-model",
        context_window_tokens=32896,
        max_output_tokens=128,
        vision=True,
        tool_calling=True,
        structured_output=True,
    )
    return ModelBinding(
        model_ref="test/test-model",
        selection_source="turn",
        provider_scope="user",
        provider=ProviderDefinition(
            name="test",
            protocol=protocol,
            base_url="https://model.example.test"
            + ("" if protocol == "anthropic_messages" else "/v1"),
            credential_ref=credential_ref,
            model_profiles=[profile],
        ),
        profile=profile,
    )


def event(data, name=None):
    prefix = f"event: {name}\n" if name else ""
    return prefix + "data: " + json.dumps(data) + "\n\n"


def chat_stream():
    base = {
        "id": "chatcmpl_test",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "test-model",
    }
    return (
        event(
            {
                **base,
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": "Hello"},
                        "finish_reason": None,
                    }
                ],
            }
        )
        + event({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        + event(
            {
                **base,
                "choices": [],
                "usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5},
            }
        )
        + "data: [DONE]\n\n"
    )


def anthropic_stream():
    frames = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_test",
                "type": "message",
                "role": "assistant",
                "model": "test-model",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 4, "output_tokens": 0},
            },
        },
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": "Hello"},
        },
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 1},
        },
        {"type": "message_stop"},
    ]
    return "".join(event(frame, frame["type"]) for frame in frames)


def responses_stream():
    message = {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": "Hello", "annotations": []}],
    }
    response = {
        "id": "resp_test",
        "object": "response",
        "created_at": 1,
        "model": "test-model",
        "status": "completed",
        "output": [message],
        "error": None,
        "incomplete_details": None,
        "parallel_tool_calls": True,
        "metadata": {},
        "tools": [],
        "tool_choice": "auto",
        "temperature": None,
        "top_p": None,
        "usage": {
            "input_tokens": 4,
            "output_tokens": 1,
            "total_tokens": 5,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 0},
        },
    }
    frames = [
        {
            "type": "response.created",
            "response": {**response, "status": "in_progress", "output": [], "usage": None},
        },
        {
            "type": "response.output_item.added",
            "output_index": 0,
            "item": {**message, "status": "in_progress", "content": []},
        },
        {
            "type": "response.content_part.added",
            "output_index": 0,
            "content_index": 0,
            "item_id": "msg_test",
            "part": {"type": "output_text", "text": "", "annotations": []},
        },
        {
            "type": "response.output_text.delta",
            "output_index": 0,
            "content_index": 0,
            "item_id": "msg_test",
            "delta": "Hello",
        },
        {
            "type": "response.output_text.done",
            "output_index": 0,
            "content_index": 0,
            "item_id": "msg_test",
            "text": "Hello",
        },
        {"type": "response.output_item.done", "output_index": 0, "item": message},
        {"type": "response.completed", "response": response},
    ]
    return "".join(
        event({**frame, "sequence_number": index}, frame["type"])
        for index, frame in enumerate(frames)
    )


STREAMS = {
    "openai_chat": chat_stream,
    "openai_responses": responses_stream,
    "anthropic_messages": anthropic_stream,
}


async def key_reference(credentials, monkeypatch):
    monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", "scoped-test-key")
    result = await credentials.create(
        EnvironmentCredentialCreate(
            source="env",
            kind="provider_api_key",
            write_scope=WriteScope(scope="user"),
            env_var="ZEEK_MODEL_TEST_KEY",
        ),
        "key",
    )
    return result.body["id"]


@pytest.mark.parametrize(
    "protocol,path",
    [
        ("openai_chat", "/v1/chat/completions"),
        ("openai_responses", "/v1/responses"),
        ("anthropic_messages", "/v1/messages"),
    ],
)
async def test_native_adapters_preserve_streamed_text_usage_and_scoped_auth(
    credentials, monkeypatch, protocol, path
):
    credential_ref = await key_reference(credentials, monkeypatch)
    sent, authorized = [], []

    async def authorize(model):
        authorized.append(model.model_ref)

    def handler(request):
        sent.append(request)
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=STREAMS[protocol]()
        )

    factory = ModelFactory(credentials, authorize, transport=httpx2.MockTransport(handler))
    async with factory.open(binding(protocol, credential_ref)) as model:
        chunks = [chunk async for chunk in model.astream([HumanMessage(content="Hello")])]
    result = chunks[0]
    for chunk in chunks[1:]:
        result += chunk
    assert result.text == "Hello"
    assert {
        key: result.usage_metadata[key] for key in ["input_tokens", "output_tokens", "total_tokens"]
    } == {"input_tokens": 4, "output_tokens": 1, "total_tokens": 5}
    assert len(sent) == 1 and authorized == ["test/test-model"]
    assert sent[0].url.path == path
    assert sent[0].headers.get(
        "x-api-key" if protocol == "anthropic_messages" else "authorization"
    ) == ("scoped-test-key" if protocol == "anthropic_messages" else "Bearer scoped-test-key")
    assert "zeek-managed-credential" not in str(sent[0].headers)


@pytest.mark.parametrize("canonical", [False, True])
async def test_responses_tool_screenshots_remain_image_input_without_changing_saved_history(
    credentials, canonical
):
    requests = []

    async def authorize(model):
        pass

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=responses_stream()
        )

    image = (
        {"type": "image", "base64": "AA==", "mime_type": "image/png"}
        if canonical
        else {
            "type": "image_url",
            "image_url": {"url": "data:image/png;base64,AA==", "detail": "high"},
        }
    )
    messages = [
        HumanMessage(content="Inspect the actual browser screenshot."),
        AIMessage(
            content="",
            tool_calls=[{"id": "browser-1", "name": "run_browser", "args": {}}],
        ),
        ToolMessage(
            content=[{"type": "text", "text": "Saved browser receipt"}, image],
            tool_call_id="browser-1",
        ),
    ]
    saved = [message.model_dump() for message in messages]
    factory = ModelFactory(credentials, authorize, transport=httpx2.MockTransport(handler))
    async with factory.open(binding("openai_responses")) as model:
        assert (await model.ainvoke(messages)).text == "Hello"
    assert len(requests) == 1
    (output,) = [item for item in requests[0]["input"] if item["type"] == "function_call_output"]
    assert output == {
        "type": "function_call_output",
        "call_id": "browser-1",
        "output": [
            {"type": "input_text", "text": "Saved browser receipt"},
            {
                "type": "input_image",
                "image_url": "data:image/png;base64,AA==",
                **({"detail": "high"} if not canonical else {}),
            },
        ],
    }
    assert [message.model_dump() for message in messages] == saved


@pytest.mark.parametrize("protocol", list(STREAMS))
async def test_unauthenticated_provider_never_uses_ambient_sdk_credentials(
    credentials, monkeypatch, protocol
):
    for name in ["OPENAI_API_KEY", "OPENAI_ADMIN_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"]:
        monkeypatch.setenv(name, "ambient-secret-must-not-be-used")
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "X-Ambient-Secret: ambient-header-secret")
    sent = []

    async def authorize(model):
        assert model.provider.credential_ref is None

    def handler(request):
        sent.append(request)
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=STREAMS[protocol]()
        )

    async with ModelFactory(credentials, authorize, transport=httpx2.MockTransport(handler)).open(
        binding(protocol)
    ) as model:
        result = await model.ainvoke("Hello")
        assert result.text == "Hello"
    assert not any(
        key in sent[0].headers for key in ["authorization", "x-api-key", "x-ambient-secret"]
    )


async def test_revocation_stops_the_next_request_of_an_open_model(credentials, monkeypatch):
    reference = await key_reference(credentials, monkeypatch)
    sent = []

    async def authorize(model):
        assert model.provider.credential_ref == reference

    def handler(request):
        sent.append(request)
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=chat_stream()
        )

    async with ModelFactory(credentials, authorize, transport=httpx2.MockTransport(handler)).open(
        binding("openai_chat", reference)
    ) as model:
        await model.ainvoke("First")
        await credentials.revoke(reference, 1)
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Second")
        assert failure.value.code == ErrorCode.CREDENTIAL_UNAVAILABLE
    assert len(sent) == 1


async def test_authorization_rejection_is_not_retried_by_native_agent_middleware(credentials):
    authorizations, sent = [], []

    async def deny(model):
        authorizations.append(model.model_ref)
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "This provider is not authorized.", 403)

    def handler(request):
        sent.append(request)
        raise AssertionError("A denied request must not reach the transport.")

    async with ModelFactory(credentials, deny, transport=httpx2.MockTransport(handler)).open(
        binding("openai_chat")
    ) as model:
        agent = create_agent(
            model,
            middleware=[
                ModelRetryMiddleware(
                    max_retries=3,
                    retry_on=transient_model_error,
                    on_failure="error",
                    initial_delay=0,
                    jitter=False,
                )
            ],
        )
        with pytest.raises(ServiceError) as failure:
            await agent.ainvoke({"messages": [{"role": "user", "content": "Hello"}]})
        assert failure.value.code == ErrorCode.PERMISSION_DENIED
    assert not sent
    assert authorizations == ["test/test-model"]


async def test_native_retry_recovers_rate_limit_without_sdk_retry_amplification(credentials):
    sent = []

    async def authorize(model):
        assert model.profile.structured_output

    def handler(request):
        sent.append(request)
        if len(sent) < 3:
            return httpx2.Response(
                429,
                json={
                    "error": {
                        "message": "Rate limited.",
                        "type": "rate_limit_error",
                        "code": "rate_limit",
                    }
                },
            )
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=chat_stream()
        )

    async with ModelFactory(credentials, authorize, transport=httpx2.MockTransport(handler)).open(
        binding("openai_chat")
    ) as model:
        agent = create_agent(
            model,
            middleware=[
                ModelRetryMiddleware(
                    max_retries=3,
                    retry_on=transient_model_error,
                    on_failure="error",
                    initial_delay=0,
                    jitter=False,
                )
            ],
        )
        result = await agent.ainvoke({"messages": [{"role": "user", "content": "Hello"}]})
    assert result["messages"][-1].text == "Hello"
    assert len(sent) == 3


async def test_anthropic_final_input_usage_overrides_initial_usage_without_double_counting(
    credentials,
):
    async def authorize(model):
        assert model.provider.protocol == "anthropic_messages"

    def handler(request):
        stream = anthropic_stream().replace(
            '"usage": {"output_tokens": 1}', '"usage": {"input_tokens": 6, "output_tokens": 1}'
        )
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    async with ModelFactory(credentials, authorize, transport=httpx2.MockTransport(handler)).open(
        binding("anthropic_messages")
    ) as model:
        result = await model.ainvoke("Hello")
    assert result.usage_metadata["input_tokens"] == 6
    assert result.usage_metadata["total_tokens"] == 7


async def test_native_preparation_leaves_isolated_provider_imports_in_their_worker(monkeypatch):
    from unittest.mock import Mock

    from zeekagent.adapters.models.api.models import NativeAdapterImports

    model = binding("openai_chat")
    external = model.provider.model_copy(update={"sdk_runtime_ref": "isolated-provider"})
    imports = NativeAdapterImports()
    load = Mock(side_effect=AssertionError("Isolated providers use their own worker"))
    monkeypatch.setattr("importlib.import_module", load)
    imports.prepare(model.model_copy(update={"provider": external}))
    await imports.close()
    load.assert_not_called()


async def test_first_structured_chat_request_keeps_the_service_event_loop_responsive(
    credentials, monkeypatch
):
    import asyncio
    import threading
    from functools import cached_property

    from openai import AsyncOpenAI

    loop = asyncio.get_running_loop()
    native = AsyncOpenAI.beta
    responsive = []

    @cached_property
    def cold_resource(client):
        scheduled = threading.Event()
        loop.call_soon_threadsafe(scheduled.set)
        responsive.append(scheduled.wait(0.5))
        return native.__get__(client, type(client))

    cold_resource.__set_name__(AsyncOpenAI, "beta")
    monkeypatch.setattr(AsyncOpenAI, "beta", cold_resource)

    async def authorize(_):
        pass

    def reply(request):
        assert json.loads(request.content)["response_format"] == {"type": "json_object"}
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=chat_stream()
        )

    factory = ModelFactory(credentials, authorize, transport=httpx2.MockTransport(reply))
    async with factory.open(binding("openai_chat")) as model:
        result = await model.bind(response_format={"type": "json_object"}).ainvoke("Return JSON.")
    assert result.usage_metadata["total_tokens"] == 5
    assert responsive == [True]
