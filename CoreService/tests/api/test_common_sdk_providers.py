"""Common native providers preserve public configuration and discovery job contracts."""

from uuid import uuid4

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_provider_tests import wait_job
from tests.api.test_providers import create
from tests.api.test_providers import provider_service as provider_service
from tests.api.test_run_execution import wait_status
from tests.integrations.test_common_sdk_models import COMMON, native_response, selected_sdk
from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_sdk_models import isolate_sdk_storage
from zeekagent.api.app import create_app
from zeekagent.config import AppSettings


@pytest.mark.parametrize("identifier", COMMON)
async def test_common_configuration_roundtrips_and_rejects_protocol_substitution(
    provider_service, identifier
):
    app, client = provider_service
    value = selected_sdk(identifier, "sdk_" + "a" * 64).provider.model_dump(mode="json")
    created = await create(client, definition=value)
    assert created.status_code == 201, created.text
    assert created.json()["definition"] == value
    assert_design_schema("Provider", created.json())
    assert any(d["code"] == "sdk_runtime_unavailable" for d in created.json()["diagnostics"])
    invalid = {**value, "protocol": "anthropic_messages"}
    updated = await client.patch(
        created.headers["Location"],
        json={"definition": invalid},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert updated.status_code == 422
    assert (await client.get(created.headers["Location"])).json()["definition"] == value


@pytest.mark.parametrize("protocol", ["google_genai", "ollama_chat"])
async def test_native_protocol_cannot_use_an_unregistered_custom_sdk(provider_service, protocol):
    app, client = provider_service
    value = selected_sdk("chatgroq", "sdk_" + "a" * 64).provider.model_dump(mode="json")
    value.update(protocol=protocol, integration_id=None, sdk_runtime_ref=None)
    response = await create(client, definition=value)
    assert response.status_code == 422
    assert (await client.get("/api/v1/providers")).json()["items"] == []


@pytest.mark.parametrize(
    "common_sdk", ["chatgooglegenerativeai", "chatollama", "chatgroq"], indirect=True
)
async def test_new_native_protocol_runs_and_discovers_through_http_jobs(
    common_sdk, tmp_path, monkeypatch
):
    root, identifier, reference = common_sdk
    sent = []

    def respond(request):
        sent.append(request)
        if request.method == "GET":
            if identifier == "chatgooglegenerativeai":
                assert request.url.path == "/v1beta/models"
                return httpx2.Response(200, json={"models": [{"name": "models/discovered"}]})
            if identifier == "chatollama":
                assert request.url.path == "/api/tags"
                return httpx2.Response(200, json={"models": [{"model": "discovered:latest"}]})
            assert request.url.path == "/v1/openai/v1/models"
            return httpx2.Response(200, json={"data": [{"id": "discovered", "object": "model"}]})
        return native_response(identifier)

    isolate_sdk_storage(monkeypatch, root)
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    unique = uuid4().hex
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            definition = selected_sdk(identifier, reference).provider.model_dump(mode="json")
            definition["name"] = "sdk-" + unique
            definition["model_profiles"][0]["max_input_tokens"] = 16384
            provider = await create(client, key=unique, definition=definition)
            assert provider.status_code == 201, provider.text
            assert provider.json()["diagnostics"] == []
            name = definition["model_profiles"][0]["name"]
            session = await client.post(
                "/api/v1/sessions",
                headers={"Idempotency-Key": unique},
                json={
                    "workspace_id": None,
                    "execution_mode": "trusted_local",
                    "model_ref": provider.json()["id"] + "/" + name,
                },
            )
            assert session.status_code == 201, session.text
            turn = await client.post(
                f"/api/v1/sessions/{session.json()['id']}/turns",
                headers={"Idempotency-Key": unique},
                json={"input": {"content_blocks": [{"type": "text", "text": "Hello"}]}},
            )
            assert turn.status_code == 202, turn.text
            finished = await wait_status(
                client,
                turn.json()["run_id"],
                {"succeeded", "failed", "paused", "recovery_required"},
            )
            assert finished["status"] == "succeeded", finished
            assert finished["usage"]["total_tokens"] == 5
            context = await client.get(f"/api/v1/sessions/{session.json()['id']}/context")
            assert context.status_code == 200 and context.json()["reasoning_effort"] == "high"
            assert_design_schema("Context", context.json())
            discovery = await client.post(
                f"/api/v1/providers/{provider.json()['id']}/models/discover",
                json={},
                headers={"Idempotency-Key": unique},
            )
            assert discovery.status_code == 202, discovery.text
            job = await wait_job(client, discovery.json()["job_id"])
            assert job["status"] == "succeeded", job
            models = await client.get(f"/api/v1/providers/{provider.json()['id']}/models")
            assert any(m.get("kind") == "discovered" for m in models.json()["items"])
            assert len(sent) == 2
