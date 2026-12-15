"""Exercise real isolated SDK processes with owner-brokered native HTTP responses."""

import asyncio
import json
import os
from importlib.resources import files
from pathlib import Path

import httpx2
import pytest
from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.exceptions import ContextOverflowError, ModelRateLimitError, ModelTimeoutError
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel

from tests.integrations.test_models import binding, chat_stream, event, key_reference
from tests.integrations.test_models import credentials as credentials
from tests.runtime.test_file_tools import tool_stream
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.capabilities.models.internal.integrations.provider_failures import (
    provider_failure_diagnostic,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
    SDKRuntimePlan,
)


@pytest.fixture
def sdk_runtime(tmp_path, monkeypatch):
    directory = os.environ.get("ZEEK_TEST_SDK_DATA")
    if not directory:
        pytest.skip("Set ZEEK_TEST_SDK_DATA to an installed SDK test runtime directory.")
    plan = SDKRuntimePlan.model_validate_json(
        files("zeekagent")
        .joinpath("data/sdk-runtime-locks/chatdeepseek-win32-amd64.json")
        .read_bytes()
    )
    SDKEnvironments(Path(directory)).resolve(plan.reference, "chatdeepseek")
    isolate_sdk_storage(monkeypatch, Path(directory))
    return tmp_path, plan.reference


def isolate_sdk_storage(monkeypatch, installed_directory):
    """Reuse immutable installed interpreters while each API test owns separate business state."""
    original = SDKEnvironments.resolve_runtime
    installed = SDKEnvironments(installed_directory)
    monkeypatch.setattr(
        SDKEnvironments,
        "resolve_runtime",
        lambda self, reference, identifier: original(installed, reference, identifier),
    )


def selected_runtime(reference, credential_ref=None):
    selected = binding("openai_chat", credential_ref)
    value = selected.provider.model_dump(mode="json")
    value.update(integration_id="chatdeepseek", sdk_runtime_ref=reference)
    value["model_profiles"][0].update(reasoning=True, reasoning_effort="high")
    selected.provider = ProviderDefinition.model_validate(value)
    selected.profile = selected.provider.model_profiles[0]
    return selected


@pytest.mark.parametrize("blocked", [False, True])
async def test_native_deepseek_system_blocks_follow_the_text_only_wire_contract(
    credentials, sdk_runtime, blocked
):
    root, reference = sdk_runtime
    system = SystemMessage(
        content=[
            {"type": "text", "text": "Preserve all project permissions."},
            {
                "type": "text",
                "text": "This is an intermediate progress update, not final delivery.",
            },
        ]
        + ([{"type": "image", "url": "https://example.test/image.png"}] if blocked else [])
    )
    original = system.model_dump()
    sent = []

    async def authorize(binding):
        pass

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=chat_stream()
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference), timeout_seconds=30) as model:
        if blocked:
            with pytest.raises(ServiceError) as rejected:
                await model.ainvoke([system, HumanMessage(content="Implement the module.")])
            assert rejected.value.details["native_error"] == "ValueError"
            assert sent == []
        else:
            await model.ainvoke([system, HumanMessage(content="Implement the module.")])
            assert len(sent) == 1
            assert sent[0]["messages"][0] == {
                "role": "system",
                "content": "Preserve all project permissions.\n\n"
                "This is an intermediate progress update, not final delivery.",
            }
    assert system.model_dump() == original


async def test_native_worker_preserves_images_reasoning_usage_and_live_owner_auth(
    credentials, monkeypatch, sdk_runtime
):
    root, reference = sdk_runtime
    credential_ref = await key_reference(credentials, monkeypatch)
    selected = selected_runtime(reference, credential_ref)
    sent = []

    async def authorize(model):
        assert model.provider.sdk_runtime_ref == reference

    def respond(request):
        sent.append(request)
        stream = chat_stream().replace(
            '"content": "Hello"', '"content": "Hello", "reasoning_content": "Public reasoning"'
        )
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=30) as model:
        answer = await model.ainvoke(
            [
                HumanMessage(
                    content=[
                        {"type": "text", "text": "Describe this image."},
                        {"type": "image", "base64": "AA==", "mime_type": "image/png"},
                    ]
                )
            ]
        )
    assert answer.text == "Hello"
    assert answer.usage_metadata["total_tokens"] == 5
    assert "Public reasoning" in json.dumps(answer.model_dump())
    assert len(sent) == 1
    assert sent[0].headers["authorization"] == "Bearer scoped-test-key"
    body = json.loads(sent[0].content)
    assert body["reasoning_effort"] == "high"
    assert "image/png" in json.dumps(body) and "AA==" in json.dumps(body)
    assert "scoped-test-key" not in json.dumps(body)


async def test_worker_tool_chunks_drive_a_real_native_agent_loop(credentials, sdk_runtime):
    root, reference = sdk_runtime
    sent = []

    async def authorize(model):
        pass

    def double(value: int) -> int:
        """Double the supplied integer."""
        return value * 2

    def respond(request):
        sent.append(json.loads(request.content))
        stream = tool_stream([("double", {"value": 6})]) if len(sent) == 1 else chat_stream()
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference), timeout_seconds=30) as model:
        result = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content="Double six.")]}
        )
    assert result["messages"][-1].text == "Hello"
    assert len(sent) == 2
    assert sent[0]["tools"][0]["function"]["name"] == "double"
    assert next(x for x in sent[1]["messages"] if x["role"] == "tool")["content"] == "12"


@pytest.mark.parametrize("canonical", [False, True])
async def test_native_deepseek_tool_images_remain_images_without_mutating_saved_history(
    credentials, sdk_runtime, canonical
):
    root, reference = sdk_runtime
    sent = []

    async def authorize(model):
        pass

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=chat_stream()
        )

    image = (
        {"type": "image", "base64": "AA==", "mime_type": "image/png"}
        if canonical
        else {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}
    )
    messages = [
        HumanMessage(content="Inspect this browser result."),
        AIMessage(
            content="",
            additional_kwargs={"reasoning_content": "Inspect the actual screenshot."},
            tool_calls=[{"id": "browser-1", "name": "run_browser", "args": {}}],
        ),
        ToolMessage(
            content=[{"type": "text", "text": "Saved browser receipt"}, image],
            tool_call_id="browser-1",
        ),
    ]
    saved = [message.model_dump() for message in messages]
    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference), timeout_seconds=30) as model:
        assert (await model.ainvoke(messages)).text == "Hello"
    assert len(sent) == 1
    tool = sent[0]["messages"][-1]
    assert tool == {
        "role": "tool",
        "tool_call_id": "browser-1",
        "content": [
            {"type": "text", "text": "Saved browser receipt"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
        ],
    }
    assert sent[0]["messages"][1]["reasoning_content"] == "Inspect the actual screenshot."
    assert [message.model_dump() for message in messages] == saved


async def test_owner_permission_denial_is_not_converted_to_a_retryable_sdk_error(
    credentials, sdk_runtime
):
    root, reference = sdk_runtime
    calls = []

    async def authorize(model):
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Provider revoked.", 403)

    def respond(request):
        calls.append(request)
        return httpx2.Response(200)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference), timeout_seconds=30) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert failure.value.code == ErrorCode.PERMISSION_DENIED
    assert calls == []


async def test_unclassified_http_rejection_keeps_safe_status_without_provider_text(
    credentials, sdk_runtime
):
    root, reference = sdk_runtime

    async def authorize(model):
        pass

    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                413, json={"error": {"message": "Private prompt sk-private-value"}}
            )
        ),
    )
    async with factory.open(selected_runtime(reference), timeout_seconds=30) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert failure.value.details["http_status"] == 413
    assert "sk-private" not in str(failure.value.details)
    assert "Private prompt" not in str(failure.value.details)


async def test_payment_required_has_actionable_diagnostic_without_retry(credentials, sdk_runtime):
    root, reference = sdk_runtime
    sent = []

    async def authorize(model):
        pass

    def reject(request):
        sent.append(request)
        return httpx2.Response(
            402, json={"error": {"message": "Insufficient balance. Private key sk-private"}}
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(reject)
    )
    async with factory.open(selected_runtime(reference), timeout_seconds=30) as model:
        with pytest.raises(Exception) as failure:
            await model.ainvoke("Hello")
    diagnostic = provider_failure_diagnostic(failure.value)
    assert diagnostic.code == "model_payment_required"
    assert "balance or billing" in diagnostic.message
    assert diagnostic.details == {"http_status": 402}
    assert len(sent) == 1
    assert "sk-private" not in str(diagnostic)


@pytest.mark.parametrize(
    "status,code,error_type",
    [
        (429, "rate_limit_error", ModelRateLimitError),
        (400, "context_length_exceeded", ContextOverflowError),
    ],
)
async def test_provider_errors_keep_native_classification(
    credentials, sdk_runtime, status, code, error_type
):
    root, reference = sdk_runtime

    async def authorize(model):
        pass

    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                status, json={"error": {"message": "limited", "type": code, "code": code}}
            )
        ),
    )
    async with factory.open(selected_runtime(reference), timeout_seconds=30) as model:
        try:
            with pytest.raises(error_type):
                await model.ainvoke("Hello")
        except ServiceError as error:
            pytest.fail(str(error.details))


@pytest.mark.parametrize("close_stream", [True, False])
async def test_worker_streams_before_http_completion_and_cancellation_closes_io(
    credentials, sdk_runtime, close_stream
):
    root, reference = sdk_runtime
    released, closed = asyncio.Event(), asyncio.Event()

    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            yield event(
                {
                    "id": "stream",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": "test-model",
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"role": "assistant", "content": "Early"},
                            "finish_reason": None,
                        }
                    ],
                }
            ).encode()
            await released.wait()

        async def aclose(self):
            closed.set()

    async def authorize(model):
        pass

    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, stream=Stream()
            )
        ),
    )
    async with factory.open(selected_runtime(reference), timeout_seconds=30) as model:
        stream = model.astream("Hello")
        async with asyncio.timeout(15):
            while not (chunk := await anext(stream)).text:
                pass
        assert chunk.text == "Early" and not released.is_set()
        if close_stream:
            await stream.aclose()
    await asyncio.wait_for(closed.wait(), 5)
    await stream.aclose()


async def test_worker_preserves_structured_output_binding_for_native_agent(
    credentials, sdk_runtime
):
    root, reference = sdk_runtime
    sent = []

    class Answer(BaseModel):
        result: int

    async def authorize(model):
        pass

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=chat_stream().replace('"Hello"', json.dumps('{"result": 7}')),
        )

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference), timeout_seconds=30) as model:
        result = await create_agent(model, response_format=ProviderStrategy(Answer)).ainvoke(
            {"messages": [HumanMessage(content="Return seven.")]}
        )
    assert result["structured_response"].result == 7
    assert sent[0]["response_format"]["type"] == "json_schema"
    assert sent[0]["response_format"]["json_schema"]["schema"]["required"] == ["result"]


async def test_broker_network_timeout_retains_retry_classification(credentials, sdk_runtime):
    root, reference = sdk_runtime

    async def authorize(model):
        pass

    def respond(request):
        raise httpx2.ReadTimeout("Simulated timeout", request=request)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference), timeout_seconds=30) as model:
        with pytest.raises(ModelTimeoutError):
            await model.ainvoke("Hello")


async def test_tool_artifact_remains_local_while_model_visible_content_is_forwarded(
    credentials, sdk_runtime
):
    root, reference = sdk_runtime
    sent = []

    async def authorize(model):
        pass

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=chat_stream()
        )

    artifact = object()
    messages = [
        HumanMessage(content="Double six."),
        AIMessage(
            content="", tool_calls=[{"id": "call-1", "name": "double", "args": {"value": 6}}]
        ),
        ToolMessage(content="12", tool_call_id="call-1", artifact=artifact),
    ]
    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference), timeout_seconds=30) as model:
        result = await model.ainvoke(messages)
    assert result.text == "Hello" and messages[-1].artifact is artifact
    assert sent[0]["messages"][-1] == {"role": "tool", "content": "12", "tool_call_id": "call-1"}
