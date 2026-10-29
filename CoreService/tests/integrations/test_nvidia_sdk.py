"""NVIDIA's installed SDK must respect explicit targets and the owned HTTP lifecycle."""

import json
import subprocess
from pathlib import Path

import httpx2
import pytest
from langchain_core.messages import HumanMessage

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import event
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
)

pytestmark = pytest.mark.parametrize("common_sdk", ["chatnvidia"], indirect=True)


async def authorize(binding):
    assert binding.provider.integration_id == "chatnvidia"


class ByteStream(httpx2.AsyncByteStream):
    def __init__(self, data: bytes, chunk_size: int = 65536):
        self.data = data
        self.chunk_size = chunk_size
        self.closed = False

    async def __aiter__(self):
        for index in range(0, len(self.data), self.chunk_size):
            yield self.data[index : index + self.chunk_size]

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize(
    "endpoint,name",
    [
        ("https://integrate.api.nvidia.com/v1", "user/new-vision-model"),
        ("https://integrate.api.nvidia.com/v1", "google/paligemma"),
        ("https://gateway.example.test/team/nim", "llama2_70b"),
    ],
)
async def test_explicit_targets_do_not_trigger_discovery_aliases_or_vlm_routing(
    common_sdk, credentials, endpoint, name
):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    data = selected.provider.model_dump(mode="json")
    data["base_url"] = endpoint
    data["model_profiles"][0]["name"] = name
    selected.provider = ProviderDefinition.model_validate(data)
    selected.profile = selected.provider.model_profiles[0]
    selected.model_ref = "test/" + name
    sent = []

    def respond(request):
        sent.append(request)
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=30) as model:
        answer = await model.ainvoke(
            [HumanMessage(content=[{"type": "image", "base64": "AA==", "mime_type": "image/png"}])]
        )
    assert answer.text == "Hello" and len(sent) == 1
    assert sent[0].method == "POST" and str(sent[0].url) == endpoint + "/chat/completions"
    body = json.loads(sent[0].content)
    assert body["model"] == name and body["reasoning_effort"] == "high"
    assert body["stream_options"]["include_usage"] is True
    assert body["messages"][0]["content"] == [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}
    ]
    assert "NVCF-INPUT-ASSET-REFERENCES" not in sent[0].headers


async def test_remote_image_is_forwarded_without_an_sdk_download(common_sdk, credentials):
    root, identifier, reference = common_sdk
    sent = []
    image_url = "https://images.example.test/chart.png"

    def respond(request):
        sent.append(request)
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        answer = await model.ainvoke([HumanMessage(content=[{"type": "image", "url": image_url}])])
    assert answer.text == "Hello" and len(sent) == 1
    assert sent[0].url.host == "model.example.test"
    assert json.loads(sent[0].content)["messages"][0]["content"] == [
        {"type": "image_url", "image_url": {"url": image_url}}
    ]


@pytest.mark.parametrize("style", ["fragmented-utf8", "unterminated-line"])
async def test_native_stream_preserves_fragments_final_line_and_usage(
    common_sdk, credentials, style
):
    root, identifier, reference = common_sdk
    expected = "Hello \U0001f642"
    data = {
        "id": "nvidia-stream",
        "model": "test-model",
        "choices": [
            {
                "index": 0,
                "delta": {"role": "assistant", "content": expected},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5},
    }
    encoded = ("data: " + json.dumps(data, ensure_ascii=False)).encode()
    stream = (
        ByteStream(encoded + b"\r\n\r\n", 3) if style == "fragmented-utf8" else ByteStream(encoded)
    )
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, stream=stream
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == expected and answer.usage_metadata["total_tokens"] == 5
    assert stream.closed


@pytest.mark.parametrize("status", [202, 307])
async def test_polling_and_redirect_responses_fail_without_another_request(
    common_sdk, credentials, status
):
    root, identifier, reference = common_sdk
    stream = ByteStream(b'{"request_id":"remote-pending"}')
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(
            status,
            headers={"Location": "https://other.example.test/poll", "NVCF-REQID": "pending"},
            stream=stream,
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        with pytest.raises(ServiceError) as rejected:
            await model.ainvoke("Hello")
    assert rejected.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert rejected.value.details["native_error"] == "NvidiaHTTPError"
    assert len(sent) == 1 and stream.closed


async def test_oversized_native_line_is_rejected_and_closed(common_sdk, credentials):
    root, identifier, reference = common_sdk
    stream = ByteStream(b"data: " + b"x" * (4 * 1024 * 1024))
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, stream=stream
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        with pytest.raises(ServiceError) as rejected:
            await model.ainvoke("Hello")
    assert rejected.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert rejected.value.details["native_error"] == "ValueError"
    assert stream.closed


async def test_native_stream_errors_are_not_text_or_guessed_http_status(common_sdk, credentials):
    root, identifier, reference = common_sdk
    stream = ByteStream(
        event(
            {"error": {"object": "error", "type": "rate_limit", "message": "private-test-value"}}
        ).encode()
    )
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, stream=stream
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        with pytest.raises(ServiceError) as rejected:
            await model.ainvoke("Hello")
    assert rejected.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert rejected.value.details["native_error"] == "Exception"
    assert "private-test-value" not in str(rejected.value) + str(rejected.value.details)
    assert stream.closed


def test_installed_version_drift_is_refused_before_model_construction(common_sdk):
    root, identifier, reference = common_sdk
    python = SDKEnvironments(root).resolve(reference, identifier)
    worker_modules = (
        Path(__file__).parents[2] / "src/modules/capabilities/models/internal/integrations"
    )
    code = """
import asyncio, importlib.metadata, sys
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[2])
importlib.metadata.version = lambda package: "0.0.0"
from sdk_worker_nvidia import nvidia_model
async def main():
    try:
        async with nvidia_model(None, {}, None, 1):
            raise AssertionError("Unexpected construction")
    except RuntimeError as error:
        assert str(error) == "The NVIDIA SDK version does not match its audited adapter."
        print("version-drift-rejected")
asyncio.run(main())
"""
    result = subprocess.run(
        [str(python), "-I", "-c", code, str(worker_modules), str(worker_modules.parent)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "version-drift-rejected"


@pytest.mark.parametrize("usage", [None, {"completion_tokens": 1}])
async def test_missing_or_partial_usage_does_not_become_reported_zero(
    common_sdk, credentials, usage
):
    root, identifier, reference = common_sdk

    def respond(request):
        data = {
            "choices": [{"index": 0, "delta": {"content": "Hello"}, "finish_reason": "stop"}],
        }
        if usage is not None:
            data["usage"] = usage
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=event(data))

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_sdk(identifier, reference), timeout_seconds=30) as model:
        answer = await model.ainvoke("Hello")
    assert answer.text == "Hello" and answer.usage_metadata is None
    if usage is not None:
        assert answer.additional_kwargs["incomplete_provider_usage"] == [usage]
