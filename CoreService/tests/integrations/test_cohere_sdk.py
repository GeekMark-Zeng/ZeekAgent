"""Cohere's own request controls and metadata remain distinct from OpenAI and billing units."""

import json

import httpx2
import pytest
from langchain_core.exceptions import ModelInvalidRequestError
from langchain_core.messages import AIMessage, ToolMessage

from tests.integrations.cohere_responses import cohere_response
from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_discovery import (
    discover_sdk_models,
)

pytestmark = pytest.mark.parametrize("common_sdk", ["chatcohere"], indirect=True)


async def authorize(*args):
    pass


@pytest.mark.parametrize(
    "effort,expected", [(None, None), ("none", "disabled"), ("enabled", "enabled")]
)
async def test_native_thinking_control_is_explicit(common_sdk, credentials, effort, expected):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.profile.reasoning_effort = effort
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return cohere_response()

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        assert (await model.ainvoke("Hello")).text == "Hello"
    if expected is None:
        assert "thinking" not in sent[0]
    else:
        assert sent[0]["thinking"] == {"type": expected}
    assert "reasoning_effort" not in sent[0]
    assert "request_options" not in sent[0]


async def test_unsupported_effort_level_fails_before_http(common_sdk, credentials):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.profile.reasoning_effort = "high"
    sent = []

    def respond(request):
        sent.append(request)
        return cohere_response()

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        with pytest.raises(ModelInvalidRequestError):
            await model.ainvoke("Hello")
    assert not sent


@pytest.mark.parametrize("case", ["missing", "partial", "fractional", "billed_only"])
async def test_billing_units_cannot_fill_missing_actual_usage(common_sdk, credentials, case):
    root, identifier, reference = common_sdk

    def respond(request):
        response = cohere_response(usage=case != "missing")
        text = response.text
        if case == "partial":
            text = text.replace(
                '"tokens": {"input_tokens": 4, "output_tokens": 1}', '"tokens": {"input_tokens": 4}'
            )
        elif case == "fractional":
            text = text.replace('"input_tokens": 4,', '"input_tokens": 4.5,')
        elif case == "billed_only":
            text = text.replace(
                '"tokens": {"input_tokens": 4, "output_tokens": 1}', '"tokens": null'
            )
        return httpx2.Response(200, headers=response.headers, text=text)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        result = await model.ainvoke("Hello")
    assert result.text == "Hello"
    assert result.usage_metadata is None
    if case != "missing":
        assert result.response_metadata["raw_usage"]["billed_units"]["input_tokens"] == 40


async def test_tool_schema_keeps_nested_constraints_and_optional_fields(common_sdk, credentials):
    root, identifier, reference = common_sdk
    schema = {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "properties": {"state": {"type": "string", "enum": ["ok", "bad"]}},
                    "required": ["state"],
                    "additionalProperties": False,
                },
            },
            "memo": {"type": ["string", "null"], "default": None},
        },
        "required": ["items"],
        "additionalProperties": False,
    }
    tool = {
        "type": "function",
        "function": {"name": "save", "description": "Save items.", "parameters": schema},
    }
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return cohere_response()

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        await model.bind_tools([tool], tool_choice="required").ainvoke("Save the items.")
    assert sent[0]["tools"][0]["function"]["parameters"] == schema
    assert sent[0]["tool_choice"] == "REQUIRED"


@pytest.mark.parametrize("plan", [None, "The provider's public tool plan."])
async def test_tool_history_never_invents_a_plan(common_sdk, credentials, plan):
    root, identifier, reference = common_sdk
    message = AIMessage(
        content="",
        tool_calls=[{"id": "saved-call", "name": "double", "args": {"value": 6}}],
        additional_kwargs={"tool_plan": plan} if plan is not None else {},
    )
    original = message.model_dump()
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return cohere_response()

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        await model.ainvoke([message, ToolMessage(content="12", tool_call_id="saved-call")])
    assert sent[0]["messages"][0].get("tool_plan") == plan
    assert "I will assist you" not in json.dumps(sent)
    assert message.model_dump() == original


@pytest.mark.parametrize("repeat", [False, True])
async def test_model_listing_uses_native_pagination_without_guessing_capabilities(
    common_sdk, credentials, repeat
):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    sent = []

    def respond(request):
        sent.append(request)
        assert request.url.path == "/v1/models" and request.method == "GET"
        assert request.url.params["endpoint"] == "chat"
        if len(sent) == 2:
            assert request.url.params["page_token"] == "next"
        return httpx2.Response(
            200,
            json={
                "models": [
                    {"name": "first" if len(sent) == 1 else "second", "context_length": 128000}
                ],
                "next_page_token": "next" if len(sent) == 1 or repeat else None,
            },
        )

    async with provider_clients(
        selected.provider,
        None,
        credentials,
        authorize,
        transport=httpx2.MockTransport(respond),
        discovery=True,
    ) as clients:
        if repeat:
            with pytest.raises(ServiceError):
                await discover_sdk_models(selected.provider, root, clients.http, authorize, 30)
        else:
            result = await discover_sdk_models(selected.provider, root, clients.http, authorize, 30)
            assert list(result) == ["first", "second"]
            assert all(m.max_input_tokens is None and m.vision is None for m in result.values())
    assert len(sent) == 2


@pytest.mark.parametrize("method,path", [("POST", "/v1/models"), ("GET", "/v2/chat")])
async def test_discovery_cannot_send_chat_or_write_requests(common_sdk, credentials, method, path):
    _, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(200, json={"models": []})

    async with provider_clients(
        selected.provider,
        None,
        credentials,
        authorize,
        discovery=True,
        transport=httpx2.MockTransport(respond),
    ) as clients:
        with pytest.raises(ServiceError) as failure:
            await clients.http.request(method, selected.provider.base_url + path)
    assert failure.value.code == ErrorCode.PERMISSION_DENIED
    assert not sent
