"""Abso routing, full response projection, and explicit configuration boundaries."""

import json

import httpx2
import pytest
from langchain_core.messages import HumanMessage
from pydantic import ValidationError

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import key_reference
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.contracts.internal.configuration.provider_identity import activation_digest

pytestmark = pytest.mark.parametrize("common_sdk", ["chatabso"], indirect=True)


async def authorize(binding):
    pass


async def test_abso_preserves_routing_images_effort_and_public_reasoning(
    common_sdk, credentials, monkeypatch
):
    root, identifier, runtime = common_sdk
    reference = await key_reference(credentials, monkeypatch)
    selected = selected_sdk(identifier, runtime, reference)
    monkeypatch.setenv("OPENAI_API_KEY", "unselected-secret")
    sent = []

    def respond(request):
        sent.append(request)
        raw = native_response(identifier).json()
        raw["choices"][0]["message"]["reasoning_content"] = "Public explanation"
        return httpx2.Response(200, json=raw)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    content = [
        {"type": "text", "text": "Describe"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA==", "detail": "low"}},
    ]
    async with factory.open(selected) as model:
        reply = await model.ainvoke([HumanMessage(content=content)])
    assert len(sent) == 1
    assert str(sent[0].url) == "https://model.example.test/v1/chat/completions"
    assert sent[0].headers["authorization"] == "Bearer scoped-test-key"
    body = json.loads(sent[0].content)
    assert body["messages"][-1]["content"] == content
    assert body["fastModel"] == "fast-test" and body["slowModel"] == "slow-test"
    assert body["max_tokens"] == 128 and body["reasoning_effort"] == "high"
    assert body["stream"] is False
    assert reply.text == "Hello"
    assert "Public explanation" in json.dumps(reply.model_dump())
    assert reply.usage_metadata["total_tokens"] == 5


@pytest.mark.parametrize(
    "usage",
    [
        None,
        {"prompt_tokens": 4},
        {"prompt_tokens": True, "completion_tokens": 1, "total_tokens": 2},
    ],
)
async def test_abso_unknown_usage_is_never_filled_with_zero(common_sdk, credentials, usage):
    root, identifier, runtime = common_sdk
    raw = native_response(identifier).json()
    raw["usage"] = usage
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=raw)),
    )
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        reply = await model.ainvoke("Hello")
    assert reply.text == "Hello" and reply.usage_metadata is None


@pytest.mark.parametrize(
    "raw",
    [
        {"error": "failed"},
        {"choices": []},
        {"choices": [{"message": {"role": "user", "content": "wrong"}}]},
    ],
)
async def test_abso_invalid_completion_cannot_become_success(common_sdk, credentials, raw):
    root, identifier, runtime = common_sdk
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=raw)),
    )
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert failure.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert failure.value.details["native_error"] == "ValueError"


def test_abso_route_changes_require_new_workspace_activation(common_sdk):
    _, identifier, runtime = common_sdk
    original = selected_sdk(identifier, runtime).provider
    value = original.model_dump(mode="json")
    value["abso"]["slow_model"] = "different-target"
    updated = ProviderDefinition.model_validate(value)
    assert activation_digest(original, "workspace") != activation_digest(updated, "workspace")
    value.pop("abso")
    with pytest.raises(ValidationError, match="Abso routing"):
        ProviderDefinition.model_validate(value)
