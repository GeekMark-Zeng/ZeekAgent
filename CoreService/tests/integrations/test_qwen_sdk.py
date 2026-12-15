"""Default and frozen DashScope SDK routes use the owner-brokered chat protocol."""

import json
import os
from importlib.resources import files
from pathlib import Path

import httpx2
import pytest

from tests.integrations.sdk_fixtures import bundled
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_sdk_resolution import report
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.provider_integrations import builtin_integrations
from zeekagent.modules.capabilities.models.api.models import ModelFactory
from zeekagent.modules.capabilities.models.api.sdk_environments import SDKRuntimePlan
from zeekagent.modules.capabilities.models.internal.integrations.sdk_resolution import (
    plan_from_report,
)
from zeekagent.sdk_catalog import SDK_ADAPTERS


@pytest.mark.parametrize("identifier", ["chatqwen", "chatqwq"])
def test_new_dashscope_installations_use_the_audited_chat_wheels_under_distinct_identities(
    identifier,
):
    plan = bundled(identifier)
    current = bundled("chatopenai")
    assert plan.requirements == current.requirements
    assert plan.reference != current.reference
    integration = next(item for item in builtin_integrations().items if item.id == identifier)
    assert (integration.package, integration.import_path, "openai_chat") == SDK_ADAPTERS[identifier]
    assert integration.package == "langchain-openai"
    assert integration.default_base_urls["openai_chat"].endswith("aliyuncs.com/compatible-mode/v1")


def test_bundled_sdks_exclude_the_obsolete_qwq_dependency_chain():
    catalog = files("zeekagent").joinpath("data/bundled-provider-sdks.json")
    for identifier in json.loads(catalog.read_text()):
        packages = {p.name for p in bundled(identifier).requirements.packages}
        assert not packages.intersection({"langchain-qwq", "orjson", "json-repair"}), identifier


@pytest.mark.parametrize("identifier", ["chatqwen", "chatqwq"])
def test_a_frozen_dashscope_lock_keeps_its_original_adapter_after_roundtrip(identifier):
    original = bundled("chatopenai").model_dump(mode="json")
    original["integration_id"] = identifier
    packages = original["requirements"]["packages"]
    packages.append({"name": "langchain_qwq", "version": "0.4.0", "sha256": ["a" * 64]})
    plan = SDKRuntimePlan.model_validate(original)
    restored = SDKRuntimePlan.model_validate_json(plan.model_dump_json())
    assert restored.reference == plan.reference
    assert restored.adapter[0] == "langchain-qwq"
    assert (
        restored.adapter[1]
        == {"chatqwen": "langchain_qwq.ChatQwen", "chatqwq": "langchain_qwq.ChatQwQ"}[identifier]
    )
    assert bundled(identifier).adapter[0] == "langchain-openai"


def test_a_current_resolution_must_not_change_back_to_the_recovery_adapter():
    value = report()
    value["install"] = [
        {
            "is_direct": False,
            "metadata": {"name": name, "version": version},
            "download_info": {
                "url": f"https://files.pythonhosted.org/{name}-{version}-py3-none-any.whl",
                "archive_info": {"hashes": {"sha256": "a" * 64}},
            },
        }
        for name, version in [("langchain_openai", "1.8.9"), ("langchain_qwq", "0.4.0")]
    ]
    with pytest.raises(ServiceError, match="complete, compatible"):
        plan_from_report("chatqwen", value)


async def invoke(selected, credentials, respond, **options):
    root = os.environ.get("ZEEK_TEST_SDK_DATA")
    if root is None:
        pytest.skip("Requires installed DashScope SDK environments.")

    async def authorize(binding):
        pass

    def record(value: str) -> str:
        """Save one literal string."""
        return value

    factory = ModelFactory(
        credentials, authorize, data_dir=Path(root), transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=30) as model:
        return await model.bind_tools([record], **options).ainvoke("Save two values.")


@pytest.mark.parametrize("identifier", ["chatqwen", "chatqwq"])
async def test_dashscope_wire_keeps_the_existing_output_and_tool_contract(identifier, credentials):
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return native_response(identifier)

    selected = selected_sdk(identifier, bundled(identifier).reference)
    await invoke(selected, credentials, respond, tool_choice="required")
    (payload,) = sent
    assert payload.get("max_tokens") == selected.profile.max_output_tokens
    assert "max_completion_tokens" not in payload
    assert payload["tool_choice"] == "auto"
    assert payload["parallel_tool_calls"] is True
    assert payload["stream_options"] == {"include_usage": True}


@pytest.mark.parametrize("identifier", ["chatqwen", "chatqwq"])
async def test_broker_preserves_interleaved_tool_arguments_and_usage(identifier, credentials):
    def respond(request):
        assert request.url.path.endswith("/chat/completions")
        assert json.loads(request.content)["stream"] is True
        parts = []

        def send(choices, **extra):
            frame = dict(id="batch", object="chat.completion.chunk", model="test-model", created=1)
            parts.append("data: " + json.dumps({**frame, "choices": choices, **extra}) + "\n\n")

        for index, data, start in [
            (0, '{"value":"a', True),
            (1, '{"value":"b', True),
            (1, '2"}', False),
            (0, '1"}', False),
        ]:
            call = {"index": index, "function": {"arguments": data}}
            if start:
                call.update(id=f"call_{index}", type="function")
                call["function"]["name"] = "record"
            send([{"index": 0, "delta": {"tool_calls": [call]}, "finish_reason": None}])
        send([{"index": 0, "delta": {}, "finish_reason": "tool_calls"}])
        send([], usage={"prompt_tokens": 7, "completion_tokens": 4, "total_tokens": 11})
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="".join(parts) + "data: [DONE]\n\n",
        )

    selected = selected_sdk(identifier, bundled(identifier).reference)
    answer = await invoke(selected, credentials, respond)
    assert not answer.invalid_tool_calls
    assert [(call["id"], call["name"], call["args"]) for call in answer.tool_calls] == [
        ("call_0", "record", {"value": "a1"}),
        ("call_1", "record", {"value": "b2"}),
    ]
    assert answer.usage_metadata["total_tokens"] == 11
