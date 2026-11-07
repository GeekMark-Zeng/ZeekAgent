"""Shroud's explicit upstream and agent identity remain inside managed provider authorization."""

import json

import httpx2
import pytest
import yaml
from langchain_core.messages import HumanMessage

from tests.api.contracts import assert_design_schema
from tests.api.test_provider_tests import service
from tests.api.test_providers import create, definition, register_workspace, resolve
from tests.api.test_providers import provider_service as provider_service
from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import chat_stream, key_reference
from tests.session_seeds import seed_session
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)
from zeekagent.modules.execution.internal.runtime.policy import ModelTargetPolicy

probe_service = service


def shroud_definition():
    value = definition()
    value.update(
        integration_id="1claw", shroud={"agent_id": "agent-123", "upstream_provider": "openai"}
    )
    value["model_profiles"][0].update(reasoning=True, reasoning_effort="high")
    return value


async def test_shroud_configuration_is_used_by_a_persisted_http_run(probe_service, monkeypatch):
    app, client, probe, provider = probe_service
    value = shroud_definition()
    value["credential_ref"] = await key_reference(app.state.providers.credentials, monkeypatch)
    changed = await client.patch(
        f"/api/v1/providers/{provider['id']}",
        json={"definition": value},
        headers={"If-Match": f'"{provider["version"]}"'},
    )
    assert changed.status_code == 200, changed.text
    session = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "shroud-session"},
    )
    assert session.status_code == 201, session.text
    turn = await create_turn(
        client, session.json()["id"], "shroud-turn", model_ref="test/test-model"
    )
    assert turn.status_code == 202, turn.text
    result = await wait_status(client, turn.json()["run_id"], {"succeeded", "failed"})
    assert result["status"] == "succeeded" and result["usage"]["total_tokens"] == 5
    context = await client.get(f"/api/v1/sessions/{session.json()['id']}/context")
    assert context.status_code == 200 and context.json()["reasoning_effort"] == "high"
    assert len(probe.calls) == 1 and probe.calls[0]["reasoning_effort"] == "high"


async def test_shroud_native_chat_uses_fixed_routing_and_live_agent_credentials(
    provider_service, monkeypatch
):
    app, client = provider_service
    credentials = app.state.providers.credentials
    value = shroud_definition()
    value["credential_ref"] = await key_reference(credentials, monkeypatch)
    saved = await create(client, definition=value)
    assert saved.status_code == 201, saved.text
    assert_design_schema("Provider", saved.json())
    assert saved.json()["definition"] == value
    selected = await resolve(app)
    policy = ModelTargetPolicy(app.state.connections.business, app.state.settings)
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=chat_stream()
        )

    async with ModelFactory(
        credentials, policy.authorize, transport=httpx2.MockTransport(respond)
    ).open(selected) as model:
        answer = await model.ainvoke(
            [
                HumanMessage(
                    content=[
                        {"type": "text", "text": "Describe"},
                        {"type": "image", "base64": "AA==", "mime_type": "image/png"},
                    ]
                )
            ]
        )
        monkeypatch.setenv("ZEEK_MODEL_TEST_KEY", "rotated-key")
        assert (await model.ainvoke("Again")).text == "Hello"
    assert answer.text == "Hello" and answer.usage_metadata["total_tokens"] == 5
    assert len(sent) == 2
    for request, key in zip(sent, ["scoped-test-key", "rotated-key"], strict=True):
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["X-Shroud-Provider"] == "openai"
        assert request.headers["X-Shroud-Agent-Key"] == "agent-123:" + key
        assert "Authorization" not in request.headers and "X-Shroud-Api-Key" not in request.headers
        body = json.loads(request.content)
        assert body["model"] == "test-model" and body["reasoning_effort"] == "high"
        assert body["max_completion_tokens"] == 128
        assert key not in request.content.decode()
    assert "data:image/png;base64,AA==" in sent[0].content.decode()


async def test_shroud_discovery_and_header_overrides_keep_the_same_identity(
    provider_service, monkeypatch
):
    app, client = provider_service
    credentials = app.state.providers.credentials
    value = shroud_definition()
    value["credential_ref"] = await key_reference(credentials, monkeypatch)
    assert (await create(client, definition=value)).status_code == 201
    selected = await resolve(app)
    policy = ModelTargetPolicy(app.state.connections.business, app.state.settings)
    sent = []

    async def authorize():
        await policy.authorize(selected)

    def respond(request):
        sent.append(request)
        return httpx2.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "visible-model", "object": "model", "created": 1, "owned_by": "test"}
                ],
            },
        )

    async with provider_clients(
        selected.provider,
        None,
        credentials,
        authorize,
        discovery=True,
        transport=httpx2.MockTransport(respond),
    ) as clients:
        result = await clients.async_.models.list(
            extra_headers={
                "X-Shroud-Provider": "other",
                "X-Shroud-Agent-Key": "spoofed",
                "X-Shroud-Api-Key": "unapproved-upstream-key",
                "X-Shroud-Model": "other-model",
            }
        )
    assert result.data[0].id == "visible-model" and len(sent) == 1
    assert sent[0].url.path == "/v1/models"
    assert sent[0].headers["X-Shroud-Provider"] == "openai"
    assert sent[0].headers["X-Shroud-Agent-Key"] == "agent-123:scoped-test-key"
    assert not {"x-shroud-api-key", "x-shroud-model", "authorization"} & set(sent[0].headers)


@pytest.mark.parametrize(
    "changes",
    [
        {"shroud": None},
        {"shroud": {}},
        {"shroud": {"agent_id": "agent", "upstream_provider": "openai\r\nX-Override: yes"}},
        {"shroud": {"agent_id": "agent:key", "upstream_provider": "openai"}},
        {"integration_id": None},
        {"integration_id": "chatopenai"},
        {"protocol": "openai_responses"},
        {"sdk_runtime_ref": "unvalidated-runtime"},
    ],
)
async def test_shroud_rejects_ambiguous_or_unsafe_configuration(provider_service, changes):
    app, client = provider_service
    response = await create(client, definition=shroud_definition() | changes)
    assert response.status_code == 422, response.text
    assert (await client.get("/api/v1/providers")).json()["items"] == []
    assert not (app.state.settings.data_dir / "config.yaml").exists()


async def test_shroud_accepts_locked_sdk_identity_but_reports_an_uninstalled_runtime(
    provider_service,
):
    _, client = provider_service
    reference = "sdk_" + "a" * 64
    response = await create(client, definition=shroud_definition() | {"sdk_runtime_ref": reference})
    assert response.status_code == 201, response.text
    provider = response.json()
    assert provider["definition"]["sdk_runtime_ref"] == reference
    assert provider["definition"]["shroud"] == shroud_definition()["shroud"]
    assert any(item["code"] == "sdk_runtime_unavailable" for item in provider["diagnostics"])


@pytest.mark.parametrize(
    "field,new_value", [("agent_id", "another-agent"), ("upstream_provider", "anthropic")]
)
async def test_shroud_identity_change_requires_reactivation_and_keeps_old_binding_denied(
    provider_service, tmp_path, field, new_value
):
    app, client = provider_service
    root, workspace = await register_workspace(client, tmp_path)
    saved = await create(
        client,
        definition=shroud_definition(),
        write_scope={"scope": "workspace", "workspace_id": workspace},
    )
    assert saved.status_code == 201, saved.text
    selected = await resolve(app, workspace_id=workspace)
    policy = ModelTargetPolicy(app.state.connections.business, app.state.settings)
    await policy.authorize(selected)
    path = root / ".zeek/config.yaml"
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    content["providers"]["test"]["definition"]["shroud"][field] = new_value
    path.write_text(json.dumps(content), encoding="utf-8")
    changed = (await client.get(saved.headers["Location"])).json()
    assert (
        changed["enabled"] is False and changed["diagnostics"][0]["code"] == "activation_required"
    )
    updated = await resolve(app, workspace_id=workspace)
    for candidate in [selected, updated]:
        with pytest.raises(ServiceError) as error:
            await policy.authorize(candidate)
        assert error.value.code == ErrorCode.PERMISSION_DENIED
    enabled = await client.patch(
        saved.headers["Location"],
        json={"enabled": True},
        headers={"If-Match": f'"{changed["version"]}"'},
    )
    assert enabled.status_code == 200, enabled.text
    await policy.authorize(updated)
    with pytest.raises(ServiceError):
        await policy.authorize(selected)
