"""SDK bridges and wrapper targets preserve the native output parameter."""

import json
from importlib.resources import files

import httpx2
from langchain_core.messages import AIMessageChunk, HumanMessage, message_to_dict

from tests.integrations.test_models import binding, chat_stream
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.model_delegation import (
    delegated_call,
)
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKRuntimePlan,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_models import SDKSession


async def test_sdk_request_uses_full_declared_output_capacity(credentials, monkeypatch, tmp_path):
    selected = binding("openai_chat")
    selected.profile.context_window_tokens = 1000000
    selected.profile.max_output_tokens = 384000
    plan = SDKRuntimePlan.model_validate_json(
        files("zeekagent")
        .joinpath("data/sdk-runtime-locks/chatdeepseek-win32-amd64.json")
        .read_bytes()
    )
    definition = selected.provider.model_dump(mode="json")
    definition.update(integration_id="chatdeepseek", sdk_runtime_ref=plan.reference)
    selected.provider = ProviderDefinition.model_validate(definition)
    frames = []

    async def stream(self, request):
        frames.append(request)
        yield {"message": message_to_dict(AIMessageChunk(content="Complete"))}

    async def authorize(model):
        assert model.profile.max_output_tokens == 384000

    monkeypatch.setattr(SDKSession, "stream", stream)
    factory = ModelFactory(credentials, authorize, data_dir=tmp_path)
    async with factory.open(selected) as model:
        reply = await model.ainvoke([HumanMessage(content="Hello")])
    assert reply.text == "Complete"
    assert frames[0]["parameters"]["max_tokens"] == 384000
    assert frames[0]["parameters"]["profile"]["max_output_tokens"] == 384000
    assert "max_tokens" not in frames[0]["options"]
    assert selected.profile.max_output_tokens == 384000


async def test_wrapper_delegation_preserves_both_profiles_and_forwards_request_capacity(
    credentials,
):
    parent = binding("openai_chat")
    parent.profile.context_window_tokens = 1000000
    parent.profile.max_output_tokens = 384000
    child = parent.model_copy(deep=True)
    child.model_ref = "inner/test-model"
    parent.dependencies = {"inner": child}
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=chat_stream()
        )

    async def authorize(model):
        assert model.profile.max_output_tokens == 384000

    factory = ModelFactory(credentials, authorize, transport=httpx2.MockTransport(respond))
    chunks = [
        chunk
        async for chunk in delegated_call(
            factory,
            parent,
            "inner",
            [HumanMessage(content="Hello")],
            {},
            120,
            request_output_tokens=384000,
        )
    ]
    assert "Hello" in "".join(chunk.text for chunk in chunks)
    assert requests[0]["max_completion_tokens"] == 384000
    assert parent.profile.max_output_tokens == child.profile.max_output_tokens == 384000
