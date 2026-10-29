"""Special native protocols run without fabricated model discovery."""

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_providers import create
from tests.api.test_run_execution import wait_status
from tests.integrations.test_bedrock_sdk import bedrock_response
from tests.integrations.test_common_sdk_models import common_sdk as common_sdk
from tests.integrations.test_contextual_sdk import selected_contextual
from tests.integrations.test_kinetica_sdk import kinetica_response
from tests.integrations.test_sdk_models import isolate_sdk_storage
from tests.integrations.test_vertex_sdk import vertex_response
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app

pytestmark = pytest.mark.parametrize(
    "common_sdk",
    [
        "chatcontextual",
        "chatrunpod",
        "chatkinetica",
        "chatvertexai",
        "chatanthropicvertex",
        "chatbedrock",
    ],
    indirect=True,
)


async def test_native_provider_run_context_and_unsupported_discovery(
    common_sdk, tmp_path, monkeypatch
):
    root, identifier, runtime = common_sdk
    sent = []

    def respond(request):
        sent.append(request)
        if identifier == "chatbedrock":
            return bedrock_response(text="Grounded response")
        if identifier in {"chatvertexai", "chatanthropicvertex"}:
            return vertex_response(identifier, text="Grounded response")
        if identifier == "chatkinetica":
            return httpx2.Response(200, json=kinetica_response("Grounded response"))
        if identifier == "chatrunpod":
            return httpx2.Response(
                200,
                json={
                    "id": "runpod-http-job",
                    "status": "COMPLETED",
                    "output": "Grounded response",
                },
            )
        return httpx2.Response(200, json={"response": "Grounded response"})

    isolate_sdk_storage(monkeypatch, root)
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            definition = selected_contextual(identifier, runtime).provider.model_dump(mode="json")
            created = await create(client, key="contextual", definition=definition)
            assert created.status_code == 201, created.text
            assert_design_schema("Provider", created.json())
            assert created.json()["definition"] == definition
            provider_id = created.json()["id"]
            session = (
                await seed_session(
                    client,
                    headers={"Idempotency-Key": "session"},
                    json={
                        "workspace_id": None,
                        "execution_mode": "trusted_local",
                        "model_ref": provider_id + "/" + definition["model_profiles"][0]["name"],
                    },
                )
            ).json()
            accepted = await client.post(
                f"/api/v1/sessions/{session['id']}/turns",
                headers={"Idempotency-Key": "turn"},
                json={"input": {"content_blocks": [{"type": "text", "text": "Hello"}]}},
            )
            assert accepted.status_code == 202, accepted.text
            run = await wait_status(
                client,
                accepted.json()["run_id"],
                {"succeeded", "failed", "paused", "recovery_required"},
                timeout_seconds=30,
            )
            assert run["status"] == "succeeded", run
            assert len(sent) == 1
            if identifier in {"chatvertexai", "chatanthropicvertex"}:
                assert (
                    "/projects/test-project/locations/us-central1/publishers/" in sent[0].url.path
                )
            else:
                assert sent[0].url.path == (
                    "/model/anthropic.claude-test/converse-stream"
                    if identifier == "chatbedrock"
                    else "/v1/test-model/run"
                    if identifier == "chatrunpod"
                    else "/v1/chat/completions"
                    if identifier == "chatkinetica"
                    else "/v1/generate"
                )
            context = (await client.get(f"/api/v1/sessions/{session['id']}/context")).json()
            assert_design_schema("Context", context)
            assert context["model_ref"] == session["model_ref"]
            assert context["reasoning_effort"] is None and context["max_output_tokens"] == 128
            history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()[
                "items"
            ]
            assert any(
                block.get("text") == "Grounded response"
                for message in history
                for block in message["content_blocks"]
            )
            discovery = await client.post(
                f"/api/v1/providers/{provider_id}/models/discover",
                headers={"Idempotency-Key": "discovery"},
                json={},
            )
            assert discovery.status_code == 422, discovery.text
            assert len(sent) == 1
