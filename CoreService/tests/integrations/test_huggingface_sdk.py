"""Remote Hugging Face projection preserves canonical images and explicit model settings."""

import json

import httpx2
import pytest
from langchain_core.messages import HumanMessage

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory


@pytest.mark.parametrize("common_sdk", ["chathuggingface"], indirect=True)
@pytest.mark.parametrize(
    "image",
    [
        {"type": "image", "base64": "AA==", "mime_type": "image/png"},
        {"type": "image", "source_type": "base64", "data": "AA==", "mime_type": "image/png"},
    ],
)
async def test_canonical_image_keeps_bytes_and_history_without_enabling_reasoning(
    common_sdk, credentials, image
):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.profile.reasoning_effort = None
    message = HumanMessage(content=[{"type": "text", "text": "Describe."}, image])
    original = message.model_dump()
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
        answer = await model.ainvoke([message])
    assert answer.text == "Hello"
    assert len(sent) == 1
    assert sent[0].url.path == "/v1/chat/completions"
    body = json.loads(sent[0].content)
    assert body["model"] == selected.profile.name
    assert body["messages"][0]["content"][1] == {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64,AA=="},
    }
    assert "reasoning_effort" not in body
    assert message.model_dump() == original
