"""Partner-specific content contracts exercised through installed native SDKs."""

import json

import httpx2
import pytest
from langchain_core.messages import HumanMessage

from tests.integrations.test_common_sdk_models import (
    CLIENT_SDKS,
    EXPANDED_SDKS,
    native_response,
    selected_sdk,
)
from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_models import chat_stream
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory


@pytest.mark.parametrize("common_sdk", ["chatperplexity"], indirect=True)
async def test_perplexity_chat_image_uses_chat_blocks_without_automatic_responses_switch(
    common_sdk, credentials
):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.provider.protocol = "openai_chat"
    sent = []

    async def authorize(binding):
        pass

    def respond(request):
        sent.append(request)
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=chat_stream()
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=30) as model:
        result = await model.ainvoke(
            [
                HumanMessage(
                    content=[
                        {"type": "text", "text": "Look"},
                        {"type": "image", "base64": "AA==", "mime_type": "image/png"},
                    ]
                )
            ]
        )
    assert result.text == "Hello" and len(sent) == 1
    assert sent[0].url.path == "/chat/completions"
    body = json.loads(sent[0].content)
    assert body["messages"][0]["content"] == [
        {"type": "text", "text": "Look"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
    ]
    assert not {"input", "base_url", "http_client", "use_responses_api"}.intersection(body)


@pytest.mark.parametrize("common_sdk", ["chatperplexity"], indirect=True)
async def test_perplexity_forced_tool_selection_is_rejected_without_silently_removing_it(
    common_sdk, credentials
):
    root, identifier, reference = common_sdk
    sent = []

    async def authorize(binding):
        pass

    def double(value: int) -> int:
        """Double a number."""
        return value * 2

    def respond(request):
        sent.append(request)
        return httpx2.Response(500)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        with pytest.raises(ServiceError) as rejected:
            await model.bind_tools([double], tool_choice="required").ainvoke("Double six.")
    assert rejected.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert rejected.value.details["native_error"] == "ValueError"
    assert not sent


@pytest.mark.parametrize("common_sdk", ["chatcerebras"], indirect=True)
async def test_cerebras_rejects_an_unsupported_native_effort_without_substitution(
    common_sdk, credentials
):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.profile.reasoning_effort = "minimal"
    sent = []

    async def authorize(binding):
        pass

    def respond(request):
        sent.append(request)
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=30) as model:
        with pytest.raises(ServiceError) as rejected:
            await model.ainvoke("Hello")
    assert rejected.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert rejected.value.details["native_error"] == "ValidationError"
    assert not sent


@pytest.mark.parametrize(
    "common_sdk",
    [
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
    ],
    indirect=True,
)
async def test_unset_effort_preserves_native_default_instead_of_forcing_a_level(
    common_sdk, credentials
):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.profile.reasoning_effort = None
    sent = []

    async def authorize(binding):
        pass

    def respond(request):
        sent.append(json.loads(request.content))
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=30) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello" and len(sent) == 1
    assert "reasoning_effort" not in sent[0] and "disable_reasoning" not in sent[0]
