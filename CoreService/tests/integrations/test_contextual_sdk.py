"""Contextual Generate retains text history and declared endpoint extensions."""

import asyncio
import json

import httpx2
import pytest
from langchain.agents import create_agent
from langchain_core import exceptions as model_errors
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import key_reference
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory

pytestmark = pytest.mark.parametrize("common_sdk", ["chatcontextual"], indirect=True)


def selected_contextual(identifier, runtime, credential_ref=None):
    selected = selected_sdk(identifier, runtime, credential_ref)
    selected.profile.reasoning_effort = None
    selected.profile.reasoning = False
    selected.profile.vision = False
    selected.profile.tool_calling = False
    selected.profile.structured_output = False
    return selected


async def authorize(binding):
    pass


async def test_contextual_native_generate_preserves_history_and_system_context(
    common_sdk, credentials, monkeypatch
):
    root, identifier, runtime = common_sdk
    key = await key_reference(credentials, monkeypatch)
    monkeypatch.setenv("CONTEXTUAL_API_KEY", "unselected-key")
    monkeypatch.setenv("CONTEXTUAL_AI_API_KEY", "unselected-key")
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(200, json={"response": "Grounded answer"})

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_contextual(identifier, runtime, key)) as model:
        answer = await model.ainvoke(
            [
                SystemMessage(content="Instruction one"),
                HumanMessage(content="First question"),
                AIMessage(content="First answer"),
                SystemMessage(content="Instruction two"),
                HumanMessage(content="Follow-up question"),
            ]
        )
    assert len(sent) == 1
    assert str(sent[0].url) == "https://model.example.test/v1/generate"
    assert sent[0].headers["authorization"] == "Bearer scoped-test-key"
    body = json.loads(sent[0].content)
    assert body["system_prompt"] == "Instruction one\n\nInstruction two"
    assert body["messages"] == [
        {"role": "user", "content": "First question"},
        {"role": "assistant", "content": "First answer"},
        {"role": "user", "content": "Follow-up question"},
    ]
    assert body["knowledge"] == [""]
    assert body["model"] == "test-model" and body["max_new_tokens"] == 128
    assert "stream" not in body and "reasoning_effort" not in body
    assert answer.text == "Grounded answer" and answer.usage_metadata is None


async def test_contextual_declared_custom_endpoint_extensions_are_not_dropped(
    common_sdk, credentials
):
    root, identifier, runtime = common_sdk
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200, json={"response": "Extended answer", "reasoning_content": "Public explanation"}
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        answer = await model.ainvoke([HumanMessage(content=content)])
    assert sent[0]["messages"][0]["content"] == content
    assert sent[0]["reasoning_effort"] == "high"
    assert "Public explanation" in json.dumps(answer.model_dump())
    assert answer.usage_metadata is None


async def test_contextual_custom_tool_extension_preserves_the_approved_agent_loop(
    common_sdk, credentials
):
    root, identifier, runtime = common_sdk
    sent = []

    def double(value: int) -> int:
        """Double a value."""
        return value * 2

    def respond(request):
        sent.append(json.loads(request.content))
        if len(sent) == 1:
            return httpx2.Response(
                200,
                json={
                    "response": "",
                    "tool_calls": [
                        {
                            "id": "contextual_tool",
                            "type": "function",
                            "function": {"name": "double", "arguments": '{"value":6}'},
                        }
                    ],
                },
            )
        return httpx2.Response(200, json={"response": "Twelve"})

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        answer = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content="Double six")]}
        )
    assert answer["messages"][-1].text == "Twelve" and len(sent) == 2
    assert sent[0]["tools"][0]["function"]["name"] == "double"
    assistant = next(item for item in sent[1]["messages"] if item.get("tool_calls"))
    output = next(item for item in sent[1]["messages"] if item["role"] == "tool")
    assert output["tool_call_id"] == assistant["tool_calls"][0]["id"] == "contextual_tool"
    assert output["content"] == "12"


@pytest.mark.parametrize(
    "status,kind",
    [
        (400, "ModelInvalidRequestError"),
        (401, "ModelAuthenticationError"),
        (403, "ModelPermissionDeniedError"),
        (404, "ModelNotFoundError"),
        (422, "ModelInvalidRequestError"),
        (429, "ModelRateLimitError"),
        (503, "ModelAPIError"),
    ],
)
async def test_contextual_native_errors_keep_their_category(common_sdk, credentials, status, kind):
    root, identifier, runtime = common_sdk
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(status, json={"error": "private detail"})
        ),
    )
    async with factory.open(selected_contextual(identifier, runtime)) as model:
        with pytest.raises(getattr(model_errors, kind)) as failure:
            await model.ainvoke("Hello")
    assert "private detail" not in str(failure.value)


@pytest.mark.parametrize("raw", [{}, {"response": 5}, {"response": "partial", "error": "failed"}])
async def test_contextual_malformed_response_is_not_success(common_sdk, credentials, raw):
    root, identifier, runtime = common_sdk
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=raw)),
    )
    async with factory.open(selected_contextual(identifier, runtime)) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert failure.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


async def test_contextual_cancel_releases_the_inflight_request(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    started, stopped = asyncio.Event(), asyncio.Event()

    async def respond(request):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_contextual(identifier, runtime)) as model:
        task = asyncio.create_task(model.ainvoke("Hello"))
        await asyncio.wait_for(started.wait(), 20)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    await asyncio.wait_for(stopped.wait(), 5)


async def test_contextual_revocation_prevents_native_dispatch(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    sent = []

    async def deny(binding):
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Revoked", 403)

    def respond(request):
        sent.append(request)
        return httpx2.Response(200, json={"response": "Unexpected"})

    factory = ModelFactory(
        credentials, deny, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_contextual(identifier, runtime)) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert failure.value.code == ErrorCode.PERMISSION_DENIED and not sent
