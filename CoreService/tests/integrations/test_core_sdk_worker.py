"""Real worker protocol execution for formerly bundled provider adapters."""

import json
import os
import sys
from pathlib import Path

import httpx2
import pytest
from langchain.agents import create_agent
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from tests.integrations.test_models import anthropic_stream, binding, chat_stream, responses_stream
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.api.models import ModelFactory
from zeekagent.modules.capabilities.models.api.sdk_environments import SDKEnvironments


@pytest.mark.parametrize(
    "identifier,protocol",
    [
        ("chatopenai", "openai_chat"),
        ("chatopenai", "openai_responses"),
        ("chatanthropic", "anthropic_messages"),
        ("chatanthropictools", "anthropic_messages"),
        ("synthorai", "anthropic_messages"),
        ("azurechatopenai", "openai_chat"),
    ],
)
async def test_installed_core_adapter_streams_through_owner_transport(
    credentials, tmp_path, monkeypatch, identifier, protocol
):
    # Use the test environment's real installed SDKs; the worker and HTTP relay are unmocked.
    monkeypatch.setattr(SDKEnvironments, "resolve", lambda *args: Path(sys.executable))
    selected = binding(protocol)
    definition = selected.provider.model_dump(mode="json")
    definition.update(integration_id=identifier, sdk_runtime_ref="sdk_" + "a" * 64)
    if identifier == "azurechatopenai":
        definition.update(
            base_url="https://model.example.test", azure_openai={"api_version": "2024-10-21"}
        )
    current = os.environ.get("ZEEK_TEST_CURRENT_SDK_DATA")
    if identifier == "chatopenai" and current:
        from zeekagent.modules.capabilities.models.api.sdk_installation import SDKInstaller

        installer = SDKInstaller(Path(current))
        plan = installer.inspect(identifier)
        definition["sdk_runtime_ref"] = plan.reference
        monkeypatch.setattr(
            SDKEnvironments,
            "resolve",
            lambda self, reference, integration: (
                SDKInstaller(Path(current)).environments.directory(reference)
                / "environment"
                / "Scripts"
                / "python.exe"
            ),
        )
    selected.provider = ProviderDefinition.model_validate(definition)
    requests = []
    authorizations = []

    async def authorize(model):
        authorizations.append(model.provider.sdk_runtime_ref)

    def respond(request):
        requests.append(request)
        stream = (
            anthropic_stream()
            if protocol == "anthropic_messages"
            else responses_stream()
            if protocol == "openai_responses"
            else chat_stream()
        )
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    factory = ModelFactory(
        credentials, authorize, data_dir=tmp_path, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, timeout_seconds=30) as model:
        answer = await model.ainvoke([HumanMessage(content="Hello")])
    assert answer.text == "Hello"
    assert len(requests) == 1
    assert len(authorizations) >= 2
    assert answer.usage_metadata["total_tokens"] == 5
    assert "zeek-managed-credential" not in json.dumps(json.loads(requests[0].content))


@pytest.mark.parametrize("protocol", ["openai_chat", "openai_responses", "anthropic_messages"])
async def test_core_worker_preserves_native_structured_output(
    credentials, tmp_path, monkeypatch, protocol
):
    monkeypatch.setattr(SDKEnvironments, "resolve", lambda *args: Path(sys.executable))
    selected = binding(protocol)
    definition = selected.provider.model_dump(mode="json")
    definition.update(
        integration_id="chatanthropic" if protocol == "anthropic_messages" else "chatopenai",
        sdk_runtime_ref="sdk_" + "a" * 64,
    )
    selected.provider = ProviderDefinition.model_validate(definition)
    requests = []

    class Report(BaseModel):
        ok: bool

    async def authorize(model):
        pass

    def respond(request):
        requests.append(json.loads(request.content))
        stream = (
            anthropic_stream()
            if protocol == "anthropic_messages"
            else responses_stream()
            if protocol == "openai_responses"
            else chat_stream()
        ).replace('"Hello"', json.dumps('{"ok":true}'))
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    async with ModelFactory(
        credentials, authorize, data_dir=tmp_path, transport=httpx2.MockTransport(respond)
    ).open(selected, timeout_seconds=30) as model:
        result = await create_agent(model, response_format=ProviderStrategy(Report)).ainvoke(
            {"messages": [HumanMessage(content="Return a report.")]}
        )
    assert result["structured_response"] == Report(ok=True)
    assert len(requests) == 1
    payload = requests[0]
    schema = (
        payload["output_config"]["format"]
        if protocol == "anthropic_messages"
        else payload["text"]["format"]
        if protocol == "openai_responses"
        else payload["response_format"]["json_schema"]
    )
    assert schema["schema"]["properties"]["ok"]["type"] == "boolean"


async def test_core_worker_preserves_tool_results_across_agent_calls(
    credentials, tmp_path, monkeypatch
):
    from tests.runtime.test_file_tools import tool_stream

    monkeypatch.setattr(SDKEnvironments, "resolve", lambda *args: Path(sys.executable))
    selected = binding("openai_chat")
    definition = selected.provider.model_dump(mode="json")
    definition.update(integration_id="chatopenai", sdk_runtime_ref="sdk_" + "a" * 64)
    selected.provider = ProviderDefinition.model_validate(definition)
    requests = []
    effects = []

    def double(value: int) -> int:
        """Double the supplied integer."""
        effects.append(value)
        return value * 2

    async def authorize(model):
        pass

    def respond(request):
        requests.append(json.loads(request.content))
        stream = tool_stream([("double", {"value": 6})]) if len(requests) == 1 else chat_stream()
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=stream)

    async with ModelFactory(
        credentials, authorize, data_dir=tmp_path, transport=httpx2.MockTransport(respond)
    ).open(selected, timeout_seconds=30) as model:
        result = await create_agent(model, tools=[double]).ainvoke(
            {"messages": [HumanMessage(content="Double six.")]}
        )
    assert result["messages"][-1].text == "Hello"
    assert effects == [6]
    assert len(requests) == 2
    assert (
        next(item for item in requests[1]["messages"] if item["role"] == "tool")["content"] == "12"
    )
