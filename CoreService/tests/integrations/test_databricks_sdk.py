"""Databricks uses explicit serving endpoints and preserves public custom outputs."""

import json

import httpx2
import pytest

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import event, key_reference
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory

pytestmark = pytest.mark.parametrize("common_sdk", ["chatdatabricks"], indirect=True)


async def authorize(binding):
    pass


async def test_databricks_serving_target_ignores_ambient_workspace_auth(
    common_sdk, credentials, monkeypatch
):
    root, identifier, runtime = common_sdk
    reference = await key_reference(credentials, monkeypatch)
    selected = selected_sdk(identifier, runtime, reference)
    selected.provider.base_url = "https://workspace.example.test/serving-endpoints"
    selected.profile.name = "configured-endpoint"
    selected.model_ref = "test/configured-endpoint"
    monkeypatch.setenv("DATABRICKS_HOST", "https://unselected.example.test")
    monkeypatch.setenv("DATABRICKS_TOKEN", "unselected-token")
    sent = []

    def respond(request):
        sent.append(request)
        return native_response(identifier)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        assert (await model.ainvoke("Hello")).text == "Hello"
    assert len(sent) == 1
    assert str(sent[0].url) == "https://workspace.example.test/serving-endpoints/chat/completions"
    assert sent[0].headers["authorization"] == "Bearer scoped-test-key"
    assert json.loads(sent[0].content)["model"] == "configured-endpoint"


async def test_databricks_custom_outputs_survive_native_streaming(common_sdk, credentials):
    root, identifier, runtime = common_sdk
    output = {"references": [{"document": "reference-a", "page": 4}]}
    stream = (
        event(
            {
                "id": "databricks_reply",
                "choices": [{"index": 0, "delta": {"content": "Answer"}, "finish_reason": "stop"}],
                "custom_outputs": output,
            }
        )
        + "data: [DONE]\n\n"
    )
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, text=stream
            )
        ),
    )
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        answer = await model.ainvoke("Find a reference")
    assert answer.text == "Answer"
    assert answer.response_metadata["custom_outputs"] == output
