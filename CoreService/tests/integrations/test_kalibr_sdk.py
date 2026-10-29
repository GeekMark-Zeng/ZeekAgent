"""Real Kalibr decisions delegate only to frozen core model bindings."""

import json

import httpx2
import pytest
from langchain.agents import create_agent
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.messages import HumanMessage

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response
from tests.integrations.test_models import binding, key_reference
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory

pytestmark = pytest.mark.parametrize("common_sdk", ["chatkalibr"], indirect=True)


def kalibr_binding(runtime, key=None):
    child = binding("openai_chat")
    child.model_ref = "leaf/test-model"
    child.provider.name = "leaf"
    child.profile.reasoning = True
    child.profile.reasoning_effort = "high"
    parent = child.model_copy(deep=True)
    value = parent.provider.model_dump(mode="json")
    value.update(
        name="router",
        integration_id="chatkalibr",
        protocol="kalibr_router",
        base_url="https://router.example.test",
        credential_ref=key,
        sdk_runtime_ref=runtime,
        kalibr={
            "goal": "test-goal",
            "tenant_id": "tenant-a",
            "paths": {"selected-model": "leaf/test-model"},
        },
    )
    parent.provider = ProviderDefinition.model_validate(value)
    parent.model_ref = "router/test-model"
    parent.dependencies = {"selected-model": child}
    return parent


class Starts(AsyncCallbackHandler):
    def __init__(self):
        self.models = []

    async def on_chat_model_start(self, serialized, messages, **kwargs):
        self.models.append(kwargs["run_id"])


async def test_kalibr_native_decision_preserves_images_tools_usage_and_scoped_auth(
    common_sdk, credentials, monkeypatch
):
    root, _, runtime = common_sdk
    reference = await key_reference(credentials, monkeypatch)
    selected = kalibr_binding(runtime, reference)
    sent = []
    actual = []
    authorized = []

    async def authorize(binding):
        authorized.append(binding.model_ref)

    def double(value: int) -> int:
        """Double a value."""
        return value * 2

    def respond(request):
        sent.append(request)
        if request.url.host == "router.example.test":
            assert request.url.path == "/api/v1/routing/decide"
            assert request.headers["X-API-Key"] == "scoped-test-key"
            assert request.headers["X-Tenant-ID"] == "tenant-a"
            assert json.loads(request.content)["candidate_model_ids"] == ["selected-model"]
            return httpx2.Response(200, json={"model_id": "selected-model", "trace_id": "trace-a"})
        actual.append(request)
        assert "scoped-test-key" not in request.headers.get("authorization", "")
        return native_response("chatopenai", tool=len(actual) == 1)

    counter = Starts()
    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    content = [
        {"type": "text", "text": "Double six"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
    ]
    async with factory.open(selected, callbacks=[counter]) as model:
        result = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content=content)]}
        )
    assert result["messages"][-1].text == "Hello" and len(actual) == 2 and len(sent) == 4
    assert json.loads(actual[0].content)["messages"][0]["content"] == content
    assert json.loads(actual[0].content)["reasoning_effort"] == "high"
    assert result["messages"][-1].usage_metadata["total_tokens"] == 5
    assert result["messages"][-1].response_metadata["zeek_actual_model_ref"] == "leaf/test-model"
    assert "leaf/test-model" in authorized and len(counter.models) == 2


@pytest.mark.parametrize(
    "decision",
    [
        {"model_id": "not-offered"},
        {"model_id": "selected-model", "params": {"max_tokens": 99999}},
        {"model_id": "selected-model", "tool_id": "external-tool"},
    ],
)
async def test_kalibr_cannot_expand_the_frozen_execution_scope(common_sdk, credentials, decision):
    root, _, runtime = common_sdk
    sent = []

    async def authorize(binding):
        pass

    def respond(request):
        sent.append(request)
        return httpx2.Response(200, json=decision)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(kalibr_binding(runtime)) as model:
        with pytest.raises(ServiceError):
            await model.ainvoke("Hello")
    assert len(sent) == 1 and sent[0].url.host == "router.example.test"


async def test_kalibr_rechecks_the_leaf_target_after_routing(common_sdk, credentials):
    root, _, runtime = common_sdk
    sent = []

    async def authorize(binding):
        if binding.model_ref.startswith("leaf/"):
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "Leaf target revoked.", 403)

    def respond(request):
        sent.append(request)
        return httpx2.Response(200, json={"model_id": "selected-model"})

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(kalibr_binding(runtime)) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Hello")
    assert failure.value.code == ErrorCode.PERMISSION_DENIED
    assert len(sent) == 1 and sent[0].url.host == "router.example.test"
