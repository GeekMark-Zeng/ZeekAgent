"""Watsonx uses native payloads with core-owned authentication and tool execution."""

import json

import httpx2
import pytest
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import chat_stream, key_reference
from tests.integrations.test_models import credentials as credentials
from tests.runtime.test_file_tools import tool_stream
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_discovery import (
    discover_sdk_models,
)

pytestmark = pytest.mark.parametrize("common_sdk", ["chatwatsonx"], indirect=True)


def response(tool=False):
    text = tool_stream([("double", {"value": 6})]) if tool else chat_stream()
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream"},
        text=text.replace("data: [DONE]\n\n", ""),
    )


async def authorize(binding):
    pass


@pytest.mark.parametrize("mode", ["foundation", "deployment"])
async def test_watsonx_preserves_native_scope_images_effort_and_agent_tools(
    common_sdk, credentials, monkeypatch, mode
):
    root, identifier, runtime = common_sdk
    key = await key_reference(credentials, monkeypatch)
    selected = selected_sdk(identifier, runtime, key)
    selected.provider.watsonx.mode = mode
    sent = []

    def double(value: int) -> int:
        """Double a value."""
        return value * 2

    def respond(request):
        sent.append(request)
        return response(tool=len(sent) == 1)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    content = [
        {"type": "text", "text": "Double six"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
    ]
    async with factory.open(selected) as model:
        result = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content=content)]}
        )
    assert result["messages"][-1].text == "Hello" and len(sent) == 2
    body = json.loads(sent[0].content)
    assert body["messages"][0]["content"] == content
    assert body["max_completion_tokens"] == 128 and body["reasoning_effort"] == "high"
    assert body["tools"][0]["function"]["name"] == "double"
    assert sent[0].headers["authorization"] == "Bearer scoped-test-key"
    assert dict(sent[0].url.params) == {"version": "2024-10-08"}
    if mode == "foundation":
        assert sent[0].url.path == "/ml/v1/text/chat_stream"
        assert body["project_id"] == "test-project" and body["model_id"] == "test-model"
    else:
        assert sent[0].url.path == "/ml/v1/deployments/test-model/text/chat_stream"
        assert "project_id" not in body and "model_id" not in body
    output = next(x for x in json.loads(sent[1].content)["messages"] if x["role"] == "tool")
    assert output["content"] == "12" and output["tool_call_id"]
    assert result["messages"][-1].usage_metadata["total_tokens"] == 5


async def test_watsonx_iam_key_is_exchanged_only_in_core(common_sdk, credentials, monkeypatch):
    root, identifier, runtime = common_sdk
    selected = selected_sdk(identifier, runtime, await key_reference(credentials, monkeypatch))
    selected.provider.watsonx.auth_mode = "iam_api_key"
    sent = []

    def respond(request):
        sent.append(request)
        if request.url.host == "iam.cloud.ibm.com":
            assert b"apikey=scoped-test-key" in request.content
            return httpx2.Response(200, json={"access_token": "short-lived", "expires_in": 3600})
        assert request.headers["authorization"] == "Bearer short-lived"
        return response()

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        result = await model.ainvoke("Hello")
    assert result.text == "Hello" and len(sent) == 2


async def test_watsonx_truncated_stream_fails(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    raw = response().text.split("\n\n", 1)[0] + "\n\n"
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, text=raw
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert failure.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422, 500])
async def test_watsonx_http_errors_keep_their_category(common_sdk, credentials, status):
    from langchain_core import exceptions

    root, identifier, runtime = common_sdk
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(status, json={"error": "private"})
        ),
    )
    expected = {
        400: exceptions.ModelInvalidRequestError,
        401: exceptions.ModelAuthenticationError,
        403: exceptions.ModelPermissionDeniedError,
        404: exceptions.ModelNotFoundError,
        422: exceptions.ModelInvalidRequestError,
        500: exceptions.ModelAPIError,
    }[status]
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        with pytest.raises(expected):
            await model.ainvoke("Hello")


@pytest.mark.parametrize(
    "next_page,valid",
    [
        ("/ml/v1/foundation_model_specs?version=2024-10-08&limit=100&start=page2", True),
        ("https://unselected.test/ml/v1/foundation_model_specs?version=2024-10-08", False),
        ("/ml/v1/foundation_model_specs?version=2025-01-01", False),
        ("/ml/v1/foundation_model_specs?version=2024-10-08&project_id=other", False),
    ],
)
async def test_watsonx_pagination_keeps_the_authorized_catalog(
    common_sdk, credentials, next_page, valid
):
    root, identifier, runtime = common_sdk
    selected = selected_sdk(identifier, runtime)
    sent = []

    async def permitted():
        pass

    def respond(request):
        sent.append(request)
        return httpx2.Response(
            200,
            json={
                "resources": [{"model_id": f"model-{len(sent)}"}],
                "next": {"href": next_page} if len(sent) == 1 else None,
            },
        )

    async with provider_clients(
        selected.provider,
        None,
        credentials,
        permitted,
        transport=httpx2.MockTransport(respond),
        discovery=True,
    ) as clients:
        if valid:
            models = await discover_sdk_models(selected.provider, root, clients.http, permitted, 10)
            assert list(models) == ["model-1", "model-2"] and len(sent) == 2
        else:
            with pytest.raises(ServiceError):
                await discover_sdk_models(selected.provider, root, clients.http, permitted, 10)
            assert len(sent) == 1
