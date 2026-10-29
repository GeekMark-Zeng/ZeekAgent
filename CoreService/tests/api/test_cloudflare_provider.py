"""Account routing participates in Cloudflare configuration, authorization, and activation."""

import json

import httpx2
import pytest
import yaml

from tests.api.test_providers import create, definition, register_workspace, resolve
from tests.api.test_providers import provider_service as provider_service
from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_common_sdk_models import native_response, selected_sdk
from tests.integrations.test_models import credentials as credentials
from tests.integrations.test_models import key_reference
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)
from zeekagent.modules.execution.internal.runtime.policy import ModelTargetPolicy


def cloudflare_definition():
    return selected_sdk("chatcloudflareworkersai", "sdk_" + "a" * 64).provider.model_dump(
        mode="json"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"cloudflare": None},
        {"cloudflare": {}},
        {"cloudflare": {"account_id": "../../other"}},
        {"cloudflare": {"account_id": "a" * 31}},
        {"cloudflare": {"account_id": "a" * 32, "gateway": "hidden"}},
        {"integration_id": None},
        {"integration_id": "chatopenai"},
        {"protocol": "openai_responses"},
        {"sdk_runtime_ref": None},
    ],
)
async def test_invalid_account_configuration_is_not_persisted(provider_service, changes):
    app, client = provider_service
    response = await create(client, definition=cloudflare_definition() | changes)
    assert response.status_code == 422, response.text
    assert (await client.get("/api/v1/providers")).json()["items"] == []
    assert not (app.state.settings.data_dir / "config.yaml").exists()


def test_old_provider_serialization_omits_cloudflare_options():
    original = ProviderDefinition.model_validate(definition())
    explicit = ProviderDefinition.model_validate(definition() | {"cloudflare": None})
    assert original.model_dump(mode="json") == explicit.model_dump(mode="json")
    assert "cloudflare" not in original.model_dump(mode="json")


@pytest.mark.parametrize("common_sdk", ["chatcloudflareworkersai"], indirect=True)
@pytest.mark.parametrize(
    "name", ["@cf/openai/gpt-oss-120b", "@cf/mistralai/mistral-small-3.1-24b-instruct"]
)
async def test_model_name_rules_cannot_remove_declared_limits_or_change_schema(
    common_sdk, credentials, name
):
    root, identifier, reference = common_sdk
    selected = selected_sdk(identifier, reference)
    selected.profile.name = name
    sent = []

    async def authorize(*args):
        pass

    def respond(request):
        sent.append(json.loads(request.content))
        return native_response(identifier)

    response_format = {
        "type": "json_schema",
        "json_schema": {
            "name": "Answer",
            "schema": {"type": "object", "properties": {"answer": {"type": "string"}}},
        },
    }
    factory = ModelFactory(
        credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected) as model:
        assert (await model.ainvoke("Hello", response_format=response_format)).text == "Hello"
    assert sent[0]["max_tokens"] == 128
    assert sent[0]["model"] == name
    assert sent[0]["response_format"] == response_format
    assert "guided_json" not in sent[0]


async def test_account_change_requires_reactivation_and_rejects_the_old_binding(
    provider_service, tmp_path
):
    app, client = provider_service
    root, workspace = await register_workspace(client, tmp_path)
    saved = await create(
        client,
        definition=cloudflare_definition(),
        write_scope={"scope": "workspace", "workspace_id": workspace},
    )
    assert saved.status_code == 201, saved.text
    selected = await resolve(app, workspace_id=workspace)
    policy = ModelTargetPolicy(app.state.connections.business, app.state.settings)
    await policy.authorize(selected)
    path = root / ".zeek/config.yaml"
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    content["providers"]["test"]["definition"]["cloudflare"]["account_id"] = "b" * 32
    path.write_text(json.dumps(content), encoding="utf-8")
    changed = (await client.get(saved.headers["Location"])).json()
    assert changed["enabled"] is False
    assert any(d["code"] == "activation_required" for d in changed["diagnostics"])
    updated = await resolve(app, workspace_id=workspace)
    for candidate in [selected, updated]:
        with pytest.raises(ServiceError) as failure:
            await policy.authorize(candidate)
        assert failure.value.code == ErrorCode.PERMISSION_DENIED
    enabled = await client.patch(
        saved.headers["Location"],
        json={"enabled": True},
        headers={"If-Match": f'"{changed["version"]}"'},
    )
    assert enabled.status_code == 200, enabled.text
    await policy.authorize(updated)
    with pytest.raises(ServiceError):
        await policy.authorize(selected)


@pytest.mark.parametrize(
    "suffix",
    [
        "/accounts/" + "b" * 32 + "/ai/v1/chat/completions",
        "/accounts/" + "a" * 32 + "/ai/run/model",
        "/accounts/" + "a" * 32 + "/ai/v1/chat/completions?account=other",
    ],
)
async def test_chat_transport_rejects_other_account_or_route(credentials, suffix):
    selected = ProviderDefinition.model_validate(cloudflare_definition())
    sent = []

    async def authorize():
        pass

    async with provider_clients(
        selected,
        None,
        credentials,
        authorize,
        transport=httpx2.MockTransport(lambda request: sent.append(request)),
    ) as clients:
        with pytest.raises(ServiceError) as failure:
            await clients.http.post(selected.base_url + suffix, json={})
    assert failure.value.code == ErrorCode.PERMISSION_DENIED
    assert sent == []


async def test_live_token_replaces_sdk_auth_and_gateway_overrides(credentials, monkeypatch):
    reference = await key_reference(credentials, monkeypatch)
    selected = ProviderDefinition.model_validate(
        cloudflare_definition() | {"credential_ref": reference}
    )
    sent = []

    async def authorize():
        pass

    def respond(request):
        sent.append(dict(request.headers))
        return httpx2.Response(200, json={})

    async with provider_clients(
        selected, None, credentials, authorize, transport=httpx2.MockTransport(respond)
    ) as clients:
        for key in ["first", "second"]:
            monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", key)
            await clients.http.post(
                selected.base_url + "/accounts/" + "a" * 32 + "/ai/v1/chat/completions",
                json={},
                headers={
                    "Authorization": "Bearer stale",
                    "cf-aig-gateway-id": "hidden",
                    "cf-aig-max-attempts": "5",
                    "x-session-affinity": "old",
                },
            )
    assert [headers["authorization"] for headers in sent] == ["Bearer first", "Bearer second"]
    assert all(
        not {"cf-aig-gateway-id", "cf-aig-max-attempts", "x-session-affinity"} & headers.keys()
        for headers in sent
    )
