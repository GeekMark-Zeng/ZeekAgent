"""The current Azure AI alias uses scoped OpenAI clients without project or ambient auth."""

import json

import httpx2
import pytest

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import event, key_reference
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory

pytestmark = pytest.mark.parametrize("common_sdk", ["azureaichatcompletionsmodel"], indirect=True)


async def test_azure_resource_calls_ignore_ambient_projects_and_rotate_owned_keys(
    common_sdk, credentials, monkeypatch
):
    root, identifier, runtime = common_sdk
    reference = await key_reference(credentials, monkeypatch)
    selected = selected_sdk(identifier, runtime, reference)
    selected.provider.base_url = "https://model.example.test/openai/v1"
    monkeypatch.setenv("AZURE_AI_PROJECT_ENDPOINT", "https://unselected.example.test/project")
    monkeypatch.setenv("AZURE_OPENAI_API_VERSION", "unselected-version")
    monkeypatch.setenv("AZURE_INFERENCE_CREDENTIAL", "unselected-secret")
    sent = []

    async def authorize(binding):
        pass

    def respond(request):
        sent.append(request)
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        for key in ["first-key", "second-key"]:
            monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", key)
            assert (await model.ainvoke("Hello")).text == "Hello"
    assert [request.headers["authorization"] for request in sent] == [
        "Bearer first-key",
        "Bearer second-key",
    ]
    assert all(
        str(request.url) == "https://model.example.test/openai/v1/chat/completions"
        for request in sent
    )
    assert all("api-key" not in request.headers for request in sent)
    assert all(json.loads(request.content)["max_completion_tokens"] == 128 for request in sent)


@pytest.mark.parametrize(
    "usage",
    [
        {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5},
        {"prompt_tokens": 4},
    ],
)
async def test_structured_stream_counts_complete_usage_once_and_keeps_partial_unknown(
    common_sdk, credentials, usage
):
    root, identifier, runtime = common_sdk
    wire = native_response(identifier, text='{"result":7}').text
    frames = [
        json.loads(line[6:])
        for line in wire.splitlines()
        if line.startswith("data: ") and "[DONE]" not in line
    ]
    for frame in frames:
        if frame.get("usage") is not None:
            frame["usage"] = usage

    async def authorize(binding):
        pass

    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text="".join(event(frame) for frame in frames) + "data: [DONE]\n\n",
            )
        ),
    )
    schema = {
        "type": "json_schema",
        "json_schema": {
            "name": "Answer",
            "schema": {
                "type": "object",
                "properties": {"result": {"type": "integer"}},
                "required": ["result"],
            },
        },
    }
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        answer = await model.ainvoke("Return seven", response_format=schema)
    assert json.loads(answer.text) == {"result": 7}
    if "completion_tokens" in usage:
        assert answer.usage_metadata == {"input_tokens": 4, "output_tokens": 1, "total_tokens": 5}
    else:
        assert answer.usage_metadata is None
