"""LiteLLM keeps the service's explicit protocol, model identity, and usage source."""

import json

import httpx2
import pytest
from langchain.agents import create_agent

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory


@pytest.mark.parametrize("common_sdk", ["chatlitellm"], indirect=True)
@pytest.mark.parametrize("name", ["anthropic/custom-model", "gpt-5.4", "local/custom-model"])
async def test_explicit_chat_endpoint_keeps_model_names_without_upstream_routing(
    common_sdk, credentials, name
):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.profile.name = name
    sent = []

    async def authorize(*args):
        pass

    def double(value: int) -> int:
        """Double the supplied value."""
        return value * 2

    def respond(request):
        sent.append(request)
        return native_response(identifier, tool=len(sent) == 1)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        result = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [{"role": "user", "content": "Double six."}]}
        )
    assert result["messages"][-1].text == "Hello"
    assert len(sent) == 2
    for request in sent:
        assert str(request.url) == selected.provider.base_url + "/chat/completions"
        body = json.loads(request.content)
        assert body["model"] == name
        assert body["reasoning_effort"] == "high"
        assert not {"_skip_responses_api_bridge", "client", "drop_params"}.intersection(body)
    assert any(m.type == "tool" and m.content == "12" for m in result["messages"])


@pytest.mark.parametrize("common_sdk", ["chatlitellm"], indirect=True)
async def test_missing_provider_usage_is_not_replaced_with_litellm_estimates(
    common_sdk, credentials
):
    root, identifier, reference = common_sdk

    async def authorize(*args):
        pass

    def respond(request):
        response = native_response(identifier)
        text = response.text.replace(
            '"usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5}',
            '"usage": null',
        )
        assert text != response.text
        return httpx2.Response(200, headers=response.headers, text=text)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference)) as model:
        result = await model.ainvoke("Hello")
    assert result.text == "Hello"
    assert result.usage_metadata is None


@pytest.mark.parametrize("common_sdk", ["chatlitellm"], indirect=True)
@pytest.mark.parametrize("name", ["openai/custom-model", "responses/custom-model"])
async def test_library_model_name_rewriting_is_rejected_before_http(common_sdk, credentials, name):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.profile.name = name
    sent = []

    async def authorize(*args):
        pass

    def respond(request):
        sent.append(request)
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert failure.value.details["native_error"] == "ValueError"
    assert not sent
