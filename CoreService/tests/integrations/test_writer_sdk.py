"""Writer tool history uses valid JSON for native model-specific argument fields."""

import json

import httpx2
import pytest
from langchain_core.messages import AIMessage, ToolMessage

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)


@pytest.mark.parametrize("common_sdk", ["chatwriter"], indirect=True)
@pytest.mark.parametrize(
    "name,field", [("palmyra-x5", "parameters"), ("custom-model", "arguments")]
)
async def test_tool_history_preserves_json_values_and_native_argument_alias(
    common_sdk, credentials, name, field
):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.profile.name = name
    payload = {"enabled": True, "missing": None, "label": 'A "quote" and backslash \\'}
    message = AIMessage(
        content="", tool_calls=[{"id": "call_saved", "name": "save", "args": payload}]
    )
    original = message.model_dump()
    sent = []

    async def authorize(*args):
        pass

    def respond(request):
        sent.append(json.loads(request.content))
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        answer = await model.ainvoke(
            [message, ToolMessage(content="Saved.", tool_call_id="call_saved")]
        )
    assert answer.text == "Hello"
    assert sent[0]["model"] == name
    call = sent[0]["messages"][0]["tool_calls"][0]
    assert call["id"] == "call_saved"
    assert json.loads(call["function"][field]) == payload
    assert message.model_dump() == original


@pytest.mark.parametrize(
    "method,path", [("POST", "/v1/models"), ("GET", "/models"), ("GET", "/v1/chat")]
)
async def test_writer_discovery_cannot_send_non_listing_requests(credentials, method, path):
    selected = selected_sdk("chatwriter", "sdk_" + "a" * 64)
    sent = []

    async def authorize():
        pass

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
