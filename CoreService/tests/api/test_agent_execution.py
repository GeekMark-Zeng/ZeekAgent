"""Custom main agents selected through HTTP reach native execution and preserve source scope."""

import json

import httpx
import httpx2

from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import binding, chat_stream
from tests.session_seeds import seed_session
from zeekagent.api.app import create_app
from zeekagent.config import AppSettings


async def test_custom_main_agent_can_be_selected_by_qualified_name_and_executed(tmp_path):
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["model_profiles"][0]["context_window_tokens"] = (
        16384 + definition["model_profiles"][0]["max_output_tokens"]
    )
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {"default_model_ref": "test/test-model"},
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        )
    )
    requests = []

    def model(request):
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=chat_stream().encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(model))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            agent = await client.post(
                "/api/v1/agents",
                headers={"Idempotency-Key": "agent"},
                json={
                    "write_scope": {"scope": "user"},
                    "definition": {
                        "name": "explainer",
                        "type": "main",
                        "description": "Explain concepts",
                        "system_prompt": "EXPLAINER_SYSTEM_PROMPT",
                        "tools": [],
                    },
                },
            )
            assert agent.status_code == 201, agent.text
            session = await seed_session(
                client,
                headers={"Idempotency-Key": "session"},
                json={
                    "workspace_id": None,
                    "execution_mode": "trusted_local",
                    "mode": "user:explainer",
                },
            )
            assert session.status_code == 201, session.text
            run = (await create_turn(client, session.json()["id"], "turn")).json()
            final = await wait_status(client, run["run_id"], {"succeeded", "failed"})
            assert final["status"] == "succeeded", final
            assert "EXPLAINER_SYSTEM_PROMPT" in json.dumps(requests[0]["messages"][0]["content"])
            assert not requests[0].get("tools")
            context = (await client.get(f"/api/v1/sessions/{session.json()['id']}/context")).json()
            assert context["agent_sources"][0]["id"] == agent.json()["id"]
            invocations = (await client.get(f"/api/v1/runs/{run['run_id']}/invocations")).json()[
                "items"
            ]
            assert invocations[0]["agent_ref"] == "user:explainer"
