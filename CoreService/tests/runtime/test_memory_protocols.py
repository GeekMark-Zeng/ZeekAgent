"""Native protocol conversion and retries preserve fresh memory injection boundaries."""

import json

import httpx
import httpx2
import pytest
from sqlalchemy import select

from tests.api.test_memories import remember
from tests.api.test_memory_context import run_query
from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import anthropic_stream, binding, responses_stream
from tests.runtime.test_model_fallback import fallback_service as fallback_service
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.persistence.context_tables import contexts


@pytest.mark.parametrize(
    "protocol,stream",
    [("anthropic_messages", anthropic_stream), ("openai_responses", responses_stream)],
)
async def test_native_protocols_receive_memory_system_content(tmp_path, protocol, stream):
    requests = []

    async def respond(request):
        payload = json.loads(request.content)
        if payload["model"] == "scope-model":
            from tests.runtime.test_intent_pipeline import decision, json_stream

            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=json_stream(decision("question")),
            )
        requests.append(payload)
        return httpx2.Response(200, headers={"Content-Type": "text/event-stream"}, text=stream())

    definition = binding(protocol).provider.model_dump(mode="json")
    auxiliary = binding("openai_chat").provider.model_dump(mode="json")
    auxiliary["name"] = "scope"
    auxiliary["model_profiles"][0]["name"] = "scope-model"
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {
                    "default_model_ref": "test/test-model",
                    "pipeline": {"intent_model_ref": "scope/scope-model"},
                },
                "providers": {
                    "test": {"enabled": True, "definition": definition},
                    "scope": {"enabled": True, "definition": auxiliary},
                },
            }
        ),
        encoding="utf-8",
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
            memory = (
                await remember(client, content="Python sorting fact for all protocols.")
            ).json()
            await run_query(client, session["id"])
            assert memory["content"] in json.dumps(requests[0])
            context = (await client.get(f"/api/v1/sessions/{session['id']}/context")).json()
            assert context["memory_ids"] == [memory["id"]]


async def test_retries_and_fallback_recheck_deleted_memory_without_reusing_the_first_prompt(
    fallback_service,
):
    app, client, session_id, calls, _, on_primary = fallback_service
    memory = (await remember(client, content="Python sorting private preference.")).json()
    deleted = False

    async def delete_after_first_request():
        nonlocal deleted
        if not deleted:
            response = await client.delete(
                f"/api/v1/memories/{memory['id']}",
                headers={"If-Match": '"1"', "Idempotency-Key": "delete"},
            )
            assert response.status_code == 204
            deleted = True

    on_primary(delete_after_first_request)
    accepted = (await create_turn(client, session_id, "fallback", text="Python sorting")).json()
    final = await wait_status(client, accepted["run_id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded"
    async with app.state.connections.business.engine.connect() as connection:
        values = list(
            (
                await connection.execute(
                    select(contexts.c.snapshot_json).order_by(contexts.c.ordinal)
                )
            ).scalars()
        )
    auxiliary = [
        value
        for value in values
        if any(item["code"] == "intent_text_projection" for item in value["diagnostics"])
    ]
    assert len(auxiliary) == 1 and auxiliary[0]["memory_ids"] == []
    values = [value for value in values if value not in auxiliary]
    assert len(values) == len(calls) == 2
    assert calls == ["test-model", "fallback"]
    assert values[0]["memory_ids"] == [memory["id"]]
    assert all(value["memory_ids"] == [] for value in values[1:])
    assert values[-1]["model_ref"] == "backup/fallback"
