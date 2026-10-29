"""Builtin selections retain native protocol execution and frozen target authorization."""

import json
import re
from pathlib import Path

import httpx2
import pytest
import yaml
from langchain_core.messages import HumanMessage

from tests.api.contracts import assert_design_schema
from tests.api.test_providers import create, definition, register_workspace, resolve
from tests.api.test_providers import provider_service as provider_service
from tests.integrations.test_models import STREAMS, binding
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.provider_integrations import builtin_integrations
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.contracts.internal.configuration.provider_identity import activation_digest
from zeekagent.modules.execution.internal.runtime.policy import ModelTargetPolicy
from zeekagent.sdk_catalog import SDK_ADAPTERS

AVAILABLE = [
    ("chatopenai", "openai_chat"),
    ("chatopenai", "openai_responses"),
    ("vllm", "openai_chat"),
    ("chatanthropic", "anthropic_messages"),
    ("chatanthropictools", "anthropic_messages"),
    ("auxen", "openai_chat"),
    ("daoxe", "openai_chat"),
    ("futurmix", "openai_chat"),
    ("snowflake-cortex-rest-api", "openai_chat"),
    ("synthorai", "openai_chat"),
    ("synthorai", "anthropic_messages"),
    ("tokenmix", "openai_chat"),
    ("tuning-engines", "openai_chat"),
]


async def test_builtin_catalog_covers_the_official_evidence_without_enabling_optional_sdks(
    provider_service,
):
    app, client = provider_service
    response = await client.get("/api/v1/provider-integrations")
    assert response.status_code == 200, response.text
    body = response.json()
    assert_design_schema("ProviderIntegrationCatalog", body)
    items = body["items"]
    # Archived discovery evidence remains the original provider coverage baseline.
    evidence = Path(__file__).parents[3] / "Docs/archive/reference/providers"
    native = json.loads(
        re.search(
            r"```json\s*(.*?)\s*```",
            (evidence / "provider-native-evidence.md").read_text(encoding="utf-8"),
            re.S,
        )[1]
    )
    community = (evidence / "provider-community-evidence.md").read_text(encoding="utf-8")
    expected = [item["entry"] for item in native]
    expected += [
        re.match(r"\| \[([^]]+)\]", line)[1]
        for line in community.splitlines()
        if line.startswith("| [") and "https://pypi.org/project/" in line
    ]
    expected += [
        "1Claw",
        "Auxen",
        "DaoXE",
        "FuturMix",
        "Snowflake Cortex REST API",
        "Synthorai",
        "TokenMix",
        "Tuning Engines",
    ]
    assert [item["name"] for item in items] == expected
    assert len(items) == len({item["id"] for item in items}) == 83
    assert all(item["built_in"] is True for item in items)
    assert {
        (item["id"], protocol) for item in items for protocol in item["supported_protocols"]
    } == set(AVAILABLE) | {
        (identifier, adapter[2]) for identifier, adapter in SDK_ADAPTERS.items()
    } | {
        ("chatperplexity", "openai_responses"),
        ("azurechatopenai", "openai_chat"),
        ("1claw", "openai_chat"),
    }
    assert sum(item["implementation_status"] == "pending" for item in items) == 0
    assert all("vision" not in item and "multimodal" not in item for item in items)
    assert (await client.get("/api/v1/providers")).json()["items"] == []
    assert not (app.state.settings.data_dir / "config.yaml").exists()
    assert (await client.get("/api/v1/provider-integrations")).headers["ETag"] == response.headers[
        "ETag"
    ]
    alias = (await client.get("/api/v1/provider-integrations/chatanthropictools")).json()
    assert alias["alias_of"] == "chatanthropic"
    assert alias["import_path"] == "langchain_anthropic.ChatAnthropic"
    assert_design_schema("ProviderIntegration", alias)
    unknown = await client.get("/api/v1/provider-integrations/not-registered")
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "resource_not_found"


@pytest.mark.parametrize("integration_id,protocol", AVAILABLE)
async def test_builtin_selection_dispatches_images_and_effort_through_its_managed_protocol(
    provider_service, integration_id, protocol
):
    app, client = provider_service
    value = binding(protocol).provider.model_dump(mode="json")
    value["integration_id"] = integration_id
    value["model_profiles"][0].update(reasoning=True, reasoning_effort="high")
    created = await create(client, definition=value)
    assert created.status_code == 201, created.text
    assert_design_schema("Provider", created.json())
    assert (await client.get(created.headers["Location"])).json()["definition"] == value
    selected = await resolve(app)
    assert selected.provider.integration_id == integration_id
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=STREAMS[protocol]()
        )

    policy = ModelTargetPolicy(app.state.connections.business, app.state.settings)
    factory = ModelFactory(
        app.state.providers.credentials, policy.authorize, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        answer = await model.ainvoke(
            [HumanMessage(content=[{"type": "image", "base64": "AA==", "mime_type": "image/png"}])]
        )
    assert answer.text == "Hello"
    assert len(sent) == 1
    request = json.loads(sent[0].content)
    expected_path = {
        "openai_chat": "/v1/chat/completions",
        "openai_responses": "/v1/responses",
        "anthropic_messages": "/v1/messages",
    }[protocol]
    assert sent[0].url.path == expected_path
    assert "image/png" in json.dumps(request) and "AA==" in json.dumps(request)
    effort = (
        request["reasoning_effort"]
        if protocol == "openai_chat"
        else request["reasoning" if protocol == "openai_responses" else "output_config"]["effort"]
    )
    assert effort == "high"
    assert "integration_id" not in request


@pytest.mark.parametrize(
    "integration_id,protocol",
    [
        ("unknown", "openai_chat"),
        ("chatollama", "openai_chat"),
        ("tokenmix", "anthropic_messages"),
    ],
)
async def test_unknown_pending_or_mismatched_selections_are_not_activated(
    provider_service, integration_id, protocol
):
    app, client = provider_service
    value = definition()
    value.update(integration_id=integration_id, protocol=protocol)
    result = await create(client, definition=value)
    assert result.status_code == 422, result.text
    assert (await client.get("/api/v1/providers")).json()["items"] == []
    assert not (app.state.settings.data_dir / "config.yaml").exists()


async def test_integration_change_requires_workspace_activation_and_rejects_frozen_binding(
    provider_service, tmp_path
):
    app, client = provider_service
    root, workspace_id = await register_workspace(client, tmp_path)
    value = definition()
    value["integration_id"] = "chatopenai"
    created = await create(
        client, definition=value, write_scope={"scope": "workspace", "workspace_id": workspace_id}
    )
    assert created.status_code == 201, created.text
    selected = await resolve(app, workspace_id=workspace_id)
    policy = ModelTargetPolicy(app.state.connections.business, app.state.settings)
    await policy.authorize(selected)
    path = root / ".zeek/config.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["providers"]["test"]["definition"]["integration_id"] = "vllm"
    path.write_text(json.dumps(document), encoding="utf-8")
    changed = (await client.get(created.headers["Location"])).json()
    assert changed["enabled"] is False
    assert changed["diagnostics"][0]["code"] == "activation_required"
    updated = await resolve(app, workspace_id=workspace_id)
    for frozen in [selected, updated]:
        with pytest.raises(ServiceError) as rejected:
            await policy.authorize(frozen)
        assert rejected.value.code == ErrorCode.PERMISSION_DENIED
    enabled = await client.patch(
        created.headers["Location"],
        json={"enabled": True},
        headers={"If-Match": f'"{changed["version"]}"'},
    )
    assert enabled.status_code == 200, enabled.text
    await policy.authorize(updated)
    with pytest.raises(ServiceError) as rejected:
        await policy.authorize(selected)
    assert rejected.value.code == ErrorCode.PERMISSION_DENIED


def test_legacy_provider_serialization_and_activation_remain_unchanged():
    value = definition()
    parsed = ProviderDefinition.model_validate(value)
    assert parsed.model_dump(mode="json") == value
    assert activation_digest(parsed, "workspace") == content_digest(
        {
            "workspace_id": "workspace",
            "protocol": value["protocol"],
            "base_url": value["base_url"],
            "credential_ref": value["credential_ref"],
            "embedding_base_url": None,
            "embedding_credential_ref": None,
        }
    )


def test_mutating_returned_catalog_cannot_change_builtin_metadata():
    owned = builtin_integrations()
    owned.items.clear()
    assert len(builtin_integrations().items) == 83
