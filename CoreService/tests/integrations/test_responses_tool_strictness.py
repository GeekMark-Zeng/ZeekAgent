"""Check explicit opt-out at the actual native Responses HTTP boundary."""

import json

import httpx2
import pytest
from langchain_core.messages import HumanMessage

from tests.integrations.sdk_fixtures import host_runtime
from tests.integrations.test_models import binding, chat_stream, responses_stream
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.encoded_files import EncodedWriteFileInput
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.api.models import ModelFactory
from zeekagent.modules.capabilities.models.api.sdk_environments import SDKEnvironments


@pytest.mark.parametrize("isolated", [True, False])
@pytest.mark.parametrize(
    "protocol,structured,expected",
    [
        ("openai_responses", False, False),
        ("openai_responses", True, None),
        ("openai_chat", False, None),
    ],
)
async def test_disabled_structured_output_opts_out_of_implicit_responses_tool_strictness(
    credentials, tmp_path, monkeypatch, protocol, structured, expected, isolated
):
    monkeypatch.setattr(SDKEnvironments, "resolve_runtime", host_runtime)
    selected = binding(protocol)
    selected.profile.structured_output = structured
    selected.profile.context_window_tokens = 1050000
    selected.profile.max_output_tokens = 128000
    if isolated:
        definition = selected.provider.model_dump(mode="json")
        definition.update(integration_id="chatopenai", sdk_runtime_ref="sdk_" + "a" * 64)
        selected.provider = ProviderDefinition.model_validate(definition)
    requests = []
    tool = {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Propose file content; this test never executes the tool.",
            "parameters": EncodedWriteFileInput.model_json_schema(),
        },
    }
    original = json.dumps(tool, sort_keys=True)

    async def authorize(model):
        assert model.profile.max_output_tokens == 128000

    def respond(request):
        requests.append(json.loads(request.content))
        stream = responses_stream() if protocol == "openai_responses" else chat_stream()
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    async with ModelFactory(
        credentials, authorize, data_dir=tmp_path, transport=httpx2.MockTransport(respond)
    ).open(selected, timeout_seconds=30) as model:
        answer = await model.bind_tools([tool]).ainvoke([HumanMessage(content="Inspect only.")])
    assert answer.text == "Hello"
    assert len(requests) == 1
    payload = requests[0]
    sent = payload["tools"][0]
    if protocol == "openai_chat":
        sent = sent["function"]
    assert sent.get("strict") is expected
    assert "_leave_strict_unset" not in payload
    assert sent["parameters"] == tool["function"]["parameters"]
    assert json.dumps(tool, sort_keys=True) == original
    assert payload.get("max_output_tokens", payload.get("max_completion_tokens")) == 128000
