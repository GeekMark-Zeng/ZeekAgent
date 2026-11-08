"""Transport evidence distinguishes requested allowances from provider completion markers."""

import gzip
import json
import sys
from pathlib import Path

import httpx2
import pytest
from langchain_core.messages import HumanMessage

from tests.integrations.test_models import binding, responses_stream
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.api.models import ModelFactory
from zeekagent.modules.capabilities.models.api.sdk_environments import SDKEnvironments


@pytest.mark.parametrize("compressed,incomplete", [(False, False), (True, True)])
async def test_responses_wire_evidence_survives_the_native_sdk_without_private_content(
    credentials, tmp_path, monkeypatch, compressed, incomplete
):
    monkeypatch.setattr(SDKEnvironments, "resolve", lambda *args: Path(sys.executable))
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
    evidence = answer.response_metadata["zeek_provider_transport"]
    assert evidence == {
        "request_count": 1,
        "request_max_output_tokens": 128000,
        "http_status": 200,
        "request_id": "req_transport_test",
        "response_id": "resp_test",
        "response_max_output_tokens": 128000,
        "response_status": "incomplete" if incomplete else "completed",
        "reported_input_tokens": 4,
        "reported_output_tokens": 1,
        "reported_reasoning_tokens": 0,
        **({"incomplete_reason": "max_output_tokens"} if incomplete else {}),
    }
    assert "private" not in json.dumps(evidence).lower()


@pytest.mark.parametrize("compressed", [False, True])
def test_transport_observer_bounds_malformed_frames_and_excludes_untrusted_metadata(compressed):
    from zeekagent.modules.capabilities.models.internal.integrations.provider_transport import (
        ProviderTransportObservation,
        safe_transport_evidence,
    )

    observer = ProviderTransportObservation()
    observer.request(httpx2.Request("POST", "https://example.test", json={"max_tokens": 128000}))
    observer.response(
        httpx2.Response(
            200,
            headers={
                "content-type": "text/event-stream",
                **({"content-encoding": "gzip"} if compressed else {}),
            },
            stream=httpx2.ByteStream(b""),
        ),
        responses_api=True,
    )
    raw = b'data: {"type": {}}\n\n' + b"data: " + b"x" * (3 * 1024 * 1024)
    observer.body(gzip.compress(raw) if compressed else raw)
    assert observer.details["observation_limit"] == "frame_size"
    assert observer.details["request_max_tokens"] == 128000
    assert safe_transport_evidence(
        {
            **observer.details,
            "request_id": "Private task text with spaces",
            "response_status": "Private provider content",
            "headers": {"authorization": "private-key"},
            "reported_output_tokens": True,
            "response_max_output_tokens": -1,
        }
    ) == {
        "request_count": 1,
        "request_max_tokens": 128000,
        "http_status": 200,
        "observation_limit": "frame_size",
    }
