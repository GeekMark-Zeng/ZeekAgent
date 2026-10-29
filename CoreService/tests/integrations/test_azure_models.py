"""Azure deployments use native LangChain messages and the managed API-key transport."""

import asyncio
import json

import httpx2
import pytest
from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.exceptions import ModelAuthenticationError
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langchain_openai import AzureChatOpenAI
from pydantic import BaseModel

from tests.integrations.test_models import binding, chat_stream, key_reference
from tests.integrations.test_models import credentials as credentials
from tests.runtime.test_file_tools import tool_stream
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)


def azure_definition(credential_ref=None):
    value = binding("openai_chat", credential_ref).provider.model_dump(mode="json")
    value.update(
        integration_id="azurechatopenai",
        azure_openai={"api_version": "2024-10-21"},
        base_url="https://resource.openai.azure.com/proxy",
    )
    value["model_profiles"][0].update(reasoning=True, reasoning_effort="high")
    return value


def azure_binding(credential_ref=None):
    provider = ProviderDefinition.model_validate(azure_definition(credential_ref))
    return binding("openai_chat").model_copy(
        update={"provider": provider, "profile": provider.model_profiles[0]}
    )


async def authorize(selected=None):
    pass


def reply(text=None):
    return httpx2.Response(
        200, headers={"content-type": "text/event-stream"}, text=text or chat_stream()
    )


async def test_azure_native_messages_effort_usage_and_rotating_scoped_key(credentials, monkeypatch):
    for name in [
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_AD_TOKEN",
        "OPENAI_API_KEY",
        "OPENAI_ORGANIZATION",
        "OPENAI_ORG_ID",
        "OPENAI_PROJECT_ID",
    ]:
        monkeypatch.setenv(name, "ambient-secret")
    monkeypatch.setenv("OPENAI_API_BASE", "https://ambient.invalid/")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://ambient.invalid/")
    monkeypatch.setenv("OPENAI_API_VERSION", "1999-01-01")
    selected = azure_binding(await key_reference(credentials, monkeypatch))
    sent = []

    def respond(request):
        sent.append(request)
        return reply()

    async with ModelFactory(credentials, authorize, transport=httpx2.MockTransport(respond)).open(
        selected
    ) as model:
        assert isinstance(model, AzureChatOpenAI)
        result = await model.ainvoke(
            [
                HumanMessage(
                    content=[
                        {"type": "text", "text": "Describe"},
                        {"type": "image", "base64": "AA==", "mime_type": "image/png"},
                    ]
                )
            ]
        )
        monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", "rotated-key")
        assert (await model.ainvoke("Again")).text == "Hello"
    assert result.text == "Hello"
    assert result.usage_metadata["total_tokens"] == 5
    assert len(sent) == 2
    for request, key in zip(sent, ["scoped-test-key", "rotated-key"], strict=True):
        assert str(request.url) == (
            "https://resource.openai.azure.com/proxy/openai/deployments/"
            "test-model/chat/completions?api-version=2024-10-21"
        )
        assert request.headers["api-key"] == key
        assert "authorization" not in request.headers
        assert "ambient" not in str(request.headers) + str(request.url)
        payload = json.loads(request.content)
        assert payload["model"] == "test-model"
        assert payload["reasoning_effort"] == "high"
        assert payload["max_completion_tokens"] == 128
        assert payload["stream_options"] == {"include_usage": True}
        assert "store" not in payload
    assert json.loads(sent[0].content)["messages"][0]["content"][1] == {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64,AA=="},
    }


async def test_azure_without_credential_does_not_use_ambient_auth(credentials, monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_AD_TOKEN", "ambient-token")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "ambient-key")
    sent = []

    def respond(request):
        sent.append(request)
        return reply()

    async with ModelFactory(credentials, authorize, transport=httpx2.MockTransport(respond)).open(
        azure_binding()
    ) as model:
        assert (await model.ainvoke("Hello")).text == "Hello"
    assert len(sent) == 1
    assert "api-key" not in sent[0].headers and "authorization" not in sent[0].headers


@pytest.mark.parametrize(
    "suffix",
    [
        "/openai/deployments/other/chat/completions?api-version=2024-10-21",
        "/openai/deployments/test-model/chat/completions?api-version=2025-01-01-preview",
        "/openai/deployments/test-model/chat/completions?api-version=2024-10-21&api-version=2024-10-21",
        "/openai/deployments/test-model/chat/completions",
        "/models?api-version=2024-10-21",
    ],
)
async def test_azure_rejects_changed_deployment_or_version_before_credentials(credentials, suffix):
    sent, authorized = [], []

    async def allowed():
        authorized.append(True)

    async with provider_clients(
        azure_binding().provider,
        None,
        credentials,
        allowed,
        model_name="test-model",
        transport=httpx2.MockTransport(lambda request: sent.append(request)),
    ) as clients:
        with pytest.raises(ServiceError) as error:
            await clients.http.post("https://resource.openai.azure.com/proxy" + suffix)
        assert error.value.code == ErrorCode.PERMISSION_DENIED
    assert not sent and not authorized


async def test_azure_agent_preserves_native_tool_roundtrip(credentials):
    sent = []

    @tool
    def echo(value: str) -> str:
        """Return the supplied value."""
        return "echo:" + value

    def respond(request):
        sent.append(json.loads(request.content))
        if len(sent) == 1:
            return reply(tool_stream([("echo", {"value": "native"})]))
        return reply()

    async with ModelFactory(credentials, authorize, transport=httpx2.MockTransport(respond)).open(
        azure_binding()
    ) as model:
        result = await create_agent(model, tools=[echo]).ainvoke(
            {"messages": [HumanMessage(content="Use echo")]}
        )
    assert result["messages"][-1].text == "Hello"
    assert len(sent) == 2
    assert sent[0]["tools"][0]["function"]["name"] == "echo"
    assert sent[1]["messages"][-1]["role"] == "tool"
    assert sent[1]["messages"][-1]["content"] == "echo:native"


async def test_azure_agent_uses_provider_json_schema(credentials):
    class Answer(BaseModel):
        value: str

    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return reply(
            chat_stream().replace('"content": "Hello"', '"content": "{\\"value\\":\\"native\\"}"')
        )

    async with ModelFactory(credentials, authorize, transport=httpx2.MockTransport(respond)).open(
        azure_binding()
    ) as model:
        result = await create_agent(model, response_format=ProviderStrategy(Answer)).ainvoke(
            {"messages": [HumanMessage(content="Return a value")]}
        )
    assert result["structured_response"].value == "native"
    assert len(sent) == 1
    assert sent[0]["response_format"]["type"] == "json_schema"
    assert sent[0]["response_format"]["json_schema"]["schema"]["required"] == ["value"]


async def test_azure_authentication_failure_has_no_hidden_retry(credentials):
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(401, json={"error": {"message": "Unauthorized", "code": "401"}})

    async with ModelFactory(credentials, authorize, transport=httpx2.MockTransport(respond)).open(
        azure_binding()
    ) as model:
        with pytest.raises(ModelAuthenticationError):
            await model.ainvoke("Hello")
    assert len(sent) == 1


async def test_azure_cancellation_closes_inflight_transport(credentials):
    started, closed = asyncio.Event(), asyncio.Event()

    async def respond(request):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            closed.set()

    async with ModelFactory(credentials, authorize, transport=httpx2.MockTransport(respond)).open(
        azure_binding()
    ) as model:
        task = asyncio.create_task(model.ainvoke("Hello"))
        await asyncio.wait_for(started.wait(), 3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert closed.is_set()
