"""Native transport preserves output and usage without retaining investigation records."""

import gzip
import json

import httpx2
import pytest
from langchain_core.messages import HumanMessage

from tests.integrations.sdk_fixtures import host_runtime
from tests.integrations.test_models import binding, responses_stream
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.api.models import ModelFactory
from zeekagent.modules.capabilities.models.api.sdk_environments import SDKEnvironments


@pytest.mark.parametrize("compressed,incomplete", [(False, False), (True, True)])
async def test_native_response_preserves_completion_without_wire_recording(
    credentials, tmp_path, monkeypatch, compressed, incomplete
):
    monkeypatch.setattr(SDKEnvironments, "resolve_runtime", host_runtime)
    selected = binding("openai_responses")
    selected.profile.context_window_tokens = 1050000
    selected.profile.max_output_tokens = 128000
    definition = selected.provider.model_dump(mode="json")
    definition.update(integration_id="chatopenai", sdk_runtime_ref="sdk_" + "a" * 64)
    selected.provider = ProviderDefinition.model_validate(definition)
    sent = []

    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            raw = responses_stream().replace(
                '"incomplete_details": null',
                '"max_output_tokens": 128000, "incomplete_details": '
                + ('{"reason":"max_output_tokens"}' if incomplete else "null"),
            )
            if incomplete:
                raw = raw.replace("response.completed", "response.incomplete").replace(
                    '"status": "completed"', '"status": "incomplete"'
                )
            raw = raw.encode()
            if compressed:
                raw = gzip.compress(raw)
            for offset in range(0, len(raw), 17):
                yield raw[offset : offset + 17]

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200,
            headers={
                "content-type": "text/event-stream",
                "x-request-id": "req_transport_test",
                "set-cookie": "private-response-cookie",
                **({"content-encoding": "gzip"} if compressed else {}),
            },
            stream=Stream(),
        )

    async def authorize(model):
        assert model.profile.max_output_tokens == 128000

    factory = ModelFactory(
        credentials, authorize, data_dir=tmp_path, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=30) as model:
        answer = await model.ainvoke([HumanMessage(content="Private task content")])
    assert answer.text == "Hello"
    assert answer.usage_metadata["total_tokens"] == 5
    assert sent[0]["max_output_tokens"] == 128000
    assert "zeek_provider_transport" not in answer.response_metadata
    assert answer.response_metadata["status"] == ("incomplete" if incomplete else "completed")
    assert "req_transport_test" not in json.dumps(answer.response_metadata)
    assert "private-response-cookie" not in json.dumps(answer.response_metadata)
