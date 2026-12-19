"""SDK provider references preserve admission identity and the public run contract."""

from uuid import uuid4

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_providers import create, resolve
from tests.api.test_providers import provider_service as provider_service
from tests.api.test_run_execution import wait_status
from tests.integration.test_models import chat_stream
from tests.integration.test_sdk_models import isolate_sdk_storage, selected_runtime
from tests.integration.test_sdk_models import sdk_runtime as sdk_runtime
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.policy import ModelTargetPolicy
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.service.bootstrap import create_app


async def test_missing_sdk_environment_is_visible_and_new_reference_cannot_redirect_admission(
    provider_service,
):
    app, client = provider_service
    value = selected_runtime("sdk_" + "a" * 64).provider.model_dump(mode="json")
    created = await create(client, definition=value)
    assert created.status_code == 201, created.text
    assert any(x["code"] == "sdk_runtime_unavailable" for x in created.json()["diagnostics"])
    assert_design_schema("Provider", created.json())
    frozen = await resolve(app)
    value["sdk_runtime_ref"] = "sdk_" + "b" * 64
    changed = await client.patch(
        created.headers["Location"],
        json={"definition": value},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["definition"]["sdk_runtime_ref"] == value["sdk_runtime_ref"]
    with pytest.raises(ServiceError) as denied:
        await ModelTargetPolicy(app.state.connections.business, app.state.settings).authorize(
            frozen
        )
    assert denied.value.code == ErrorCode.PERMISSION_DENIED


async def test_http_turn_uses_the_installed_sdk_and_retains_observed_context(
    sdk_runtime, tmp_path, monkeypatch
):
    directory, reference = sdk_runtime
    requests = []

    def respond(request):
        requests.append(request)
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=chat_stream()
        )

    isolate_sdk_storage(monkeypatch, directory)
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    unique = uuid4().hex
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            value = selected_runtime(reference).provider.model_dump(mode="json")
            value["name"] = "sdk-" + unique
            value["model_profiles"][0]["context_window_tokens"] = (
                16384 + value["model_profiles"][0]["max_output_tokens"]
            )
            provider = await create(client, key=unique, definition=value)
            assert provider.status_code == 201, provider.text
            assert provider.json()["diagnostics"] == []
            session = await seed_session(
                client,
                headers={"Idempotency-Key": unique},
                json={
                    "workspace_id": None,
                    "execution_mode": "trusted_local",
                    "model_ref": provider.json()["id"] + "/test-model",
                },
            )
            assert session.status_code == 201, session.text
            sid = session.json()["id"]
            turn = await client.post(
                f"/api/v1/sessions/{sid}/turns",
                headers={"Idempotency-Key": unique},
                json={"input": {"content_blocks": [{"type": "text", "text": "Hello"}]}},
            )
            assert turn.status_code == 202, turn.text
            run_id = turn.json()["run_id"]
            finished = await wait_status(
                client, run_id, {"succeeded", "failed", "paused", "recovery_required"}
            )
            assert finished["status"] == "succeeded", finished
            assert len(requests) == 1
            assert finished["usage"]["total_tokens"] == 5
            context = await client.get(f"/api/v1/sessions/{sid}/context")
            assert context.status_code == 200, context.text
            assert context.json()["reasoning_effort"] == "high"
            assert_design_schema("Context", context.json())
            configuration = await app.state.runs.configuration(run_id)
            assert configuration.model_binding.provider.sdk_runtime_ref == reference
