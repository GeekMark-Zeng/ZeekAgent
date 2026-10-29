"""Kinetica SQLAssist preserves native envelopes without implicit database actions."""

import json

import httpx2
import pytest
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage, SystemMessage

from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import selected_sdk
from tests.integrations.test_contextual_sdk import selected_contextual
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import key_reference
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory

pytestmark = pytest.mark.parametrize("common_sdk", ["chatkinetica"], indirect=True)


def kinetica_response(text="SELECT 1", tool=False):
    message = {"role": "assistant", "content": text}
    if tool:
        message.update(
            content=None,
            tool_calls=[
                {
                    "id": "tool-1",
                    "type": "function",
                    "function": {"name": "double", "arguments": '{"value":6}'},
                }
            ],
        )
    return {
        "status": "OK",
        "data": {
            "status": "OK",
            "data": {
                "id": "sql-reply",
                "model": "sqlassist-server-model",
                "choices": [
                    {
                        "index": 0,
                        "message": message,
                        "finish_reason": "tool_calls" if tool else "stop",
                    }
                ],
                "usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5},
            },
        },
    }


async def authorize(binding):
    pass


async def test_kinetica_explicit_endpoint_uses_native_context_without_database_queries(
    common_sdk, credentials, monkeypatch
):
    root, identifier, runtime = common_sdk
    key = await key_reference(credentials, monkeypatch)
    monkeypatch.setenv("KINETICA_URL", "https://unselected.test")
    monkeypatch.setenv("KINETICA_USER", "unselected-user")
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(200, json=kinetica_response())

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_contextual(identifier, runtime, key)) as model:
        answer = await model.ainvoke(
            [
                SystemMessage(content="CREATE TABLE orders (id INTEGER);"),
                HumanMessage(content="Count orders"),
            ]
        )
    assert len(sent) == 1 and str(sent[0].url) == "https://model.example.test/v1/chat/completions"
    assert sent[0].headers["authorization"] == "Bearer scoped-test-key"
    body = json.loads(sent[0].content)
    assert body["messages"] == [
        {"role": "system", "content": "CREATE TABLE orders (id INTEGER);"},
        {"role": "user", "content": "Count orders"},
    ]
    assert body["max_tokens"] == 128 and body["model"] == "test-model"
    assert answer.text == "SELECT 1" and answer.usage_metadata["total_tokens"] == 5
    assert answer.response_metadata["model_name"] == "sqlassist-server-model"


@pytest.mark.parametrize(
    "usage",
    [None, {"prompt_tokens": 4}, {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 9}],
)
async def test_kinetica_missing_or_inconsistent_usage_remains_unknown(
    common_sdk, credentials, usage
):
    root, identifier, runtime = common_sdk
    raw = kinetica_response()
    raw["data"]["data"]["usage"] = usage
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=raw)),
    )
    async with factory.open(selected_contextual(identifier, runtime)) as model:
        answer = await model.ainvoke("Generate SQL")
    assert answer.text == "SELECT 1" and answer.usage_metadata is None


@pytest.mark.parametrize(
    "raw",
    [
        {"status": "ERROR", "message": "private error"},
        {"status": "OK", "data": {"status": "ERROR", "message": "private error"}},
        {"status": "OK", "data": {"status": "OK", "data": {"choices": []}}},
    ],
)
async def test_kinetica_failure_envelopes_cannot_become_success(common_sdk, credentials, raw):
    root, identifier, runtime = common_sdk
    factory = ModelFactory(
        credentials,
        authorize,
        data_dir=root,
        transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=raw)),
    )
    async with factory.open(selected_contextual(identifier, runtime)) as model:
        with pytest.raises(ServiceError) as failure:
            await model.ainvoke("Generate SQL")
    assert failure.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert "private error" not in str(failure.value)


async def test_kinetica_declared_custom_chat_extensions_preserve_images_and_tools(
    common_sdk, credentials
):
    root, identifier, runtime = common_sdk
    sent = []

    def double(value: int) -> int:
        """Double a value."""
        return value * 2

    def respond(request):
        sent.append(json.loads(request.content))
        raw = kinetica_response("Twelve", tool=len(sent) == 1)
        raw["data"]["data"]["choices"][0]["message"]["reasoning_content"] = "Public explanation"
        return httpx2.Response(200, json=raw)

    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    content = [
        {"type": "text", "text": "Double six"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
    ]
    async with factory.open(selected_sdk(identifier, runtime)) as model:
        answer = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content=content)]}
        )
    assert answer["messages"][-1].text == "Twelve" and len(sent) == 2
    assert sent[0]["messages"][0]["content"] == content and sent[0]["reasoning_effort"] == "high"
    assert sent[0]["tools"][0]["function"]["name"] == "double"
    output = next(m for m in sent[1]["messages"] if m["role"] == "tool")
    assert output["content"] == "12" and output["tool_call_id"] == "tool-1"
    assert "Public explanation" in json.dumps(answer["messages"][-1].model_dump())
