"""Context overflow stops unsafe retries while allowing an eligible fallback candidate."""

import json

import httpx
import httpx2

from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import binding
from tests.runtime.test_model_fallback import fallback_service as fallback_service
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


async def test_small_fallback_is_skipped_and_larger_fallback_can_complete(fallback_service):
    app, client, session, calls, failures, _ = fallback_service
    path = app.state.settings.data_dir / "config.yaml"
    config = json.loads(path.read_text())
    small = config["providers"]["backup"]["definition"]
    large = json.loads(json.dumps(small))
    small["model_profiles"][0]["context_window_tokens"] = (
        1 + small["model_profiles"][0]["max_output_tokens"]
    )
    large["name"] = "large"
    large["model_profiles"][0]["name"] = "large-model"
    large["base_url"] = "https://large.example/v1"
    config["providers"]["large"] = {"enabled": True, "definition": large}
    config["providers"]["test"]["definition"]["fallback_model_refs"].append("large/large-model")
    failures["large-model"] = 0
    path.write_text(json.dumps(config))
    accepted = (await create_turn(client, session, "fallback")).json()
    final = await wait_status(client, accepted["run_id"], {"succeeded", "failed", "paused"})
    assert final["status"] == "succeeded"
    assert calls == ["test-model"] * 4 + ["large-model"]
    context = (await client.get(f"/api/v1/sessions/{session}/context")).json()
    assert context["model_ref"] == "large/large-model"


async def test_primary_input_overflow_does_not_automatically_switch_models(fallback_service):
    app, client, session, calls, *_ = fallback_service
    path = app.state.settings.data_dir / "config.yaml"
    config = json.loads(path.read_text())
    config["providers"]["test"]["definition"]["model_profiles"][0]["context_window_tokens"] = (
        1 + config["providers"]["test"]["definition"]["model_profiles"][0]["max_output_tokens"]
    )
    path.write_text(json.dumps(config))
    accepted = (await create_turn(client, session, "overflow")).json()
    final = await wait_status(client, accepted["run_id"], {"succeeded", "failed", "paused"})
    assert final["status"] == "paused"
    assert calls == []


async def test_provider_context_overflow_pauses_without_repeating_the_request(tmp_path):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx2.Response(
            400,
            json={
                "error": {
                    "message": "Input exceeds context window",
                    "type": "invalid_request_error",
                    "code": "context_length_exceeded",
                    "param": "messages",
                }
            },
        )

    definition = binding("openai_chat").provider.model_dump(mode="json")
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {"default_model_ref": "test/test-model"},
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        )
    )
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            session = (
                await seed_session(
                    client,
                    json={"workspace_id": None, "execution_mode": "trusted_local"},
                    headers={"Idempotency-Key": "session"},
                )
            ).json()
            accepted = (await create_turn(client, session["id"], "query")).json()
            final = await wait_status(client, accepted["run_id"], {"paused", "failed"})
            assert final["status"] == "paused"
            assert len(calls) == 1
            assert (
                await client.get(f"/api/v1/sessions/{session['id']}/context")
            ).status_code == 200
