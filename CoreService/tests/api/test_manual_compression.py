"""Explicit previews are source-frozen, idempotent, and affect only later admitted runs."""

import json

import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.integrations.models import ModelFactory


@pytest.fixture
async def compression(running_service):
    app, client, probe, session = running_service
    path = app.state.settings.data_dir / "config.yaml"
    config = json.loads(path.read_text(encoding="utf-8"))
    config["settings"]["context"] = {"automatic_compression": False, "recent_turns": 1}
    config["providers"]["test"]["definition"]["model_profiles"][0]["max_input_tokens"] = 16384
    path.write_text(json.dumps(config), encoding="utf-8")
    for key, text in [("old", "ORIGINAL_REQUIREMENT"), ("recent", "RECENT_REQUIREMENT")]:
        created = await create_turn(client, session, key, text=text)
        await wait_status(client, created.json()["run_id"], {"succeeded"})
    calls = []

    def respond(request):
        payload = json.loads(request.content)
        calls.append(payload)
        value = {
            "narrative": "Retained original decision",
            "facts": [],
            "constraints": [],
            "open_tasks": [],
        }
        content = (
            json_stream(value)
            if payload.get("response_format")
            else tool_stream([("ConversationSummary", value)])
        )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=content.encode()
        )

    previous = app.state.manual_compression.model.factory
    app.state.manual_compression.model.factory = ModelFactory(
        app.state.credentials, previous.authorize, transport=httpx2.MockTransport(respond)
    )
    context = (await client.get(f"/api/v1/sessions/{session}/context")).json()
    url = f"/api/v1/sessions/{session}/context/compressions"
    version = context["version"]
    headers = {"If-Match": f'"{version}"', "Idempotency-Key": "preview"}
    body = {"action": "preview", "expected_context_version": version}
    return app, client, probe, session, context, calls, url, headers, body


async def test_preview_apply_preserves_observation_and_history_and_reuses_exact_summary(
    compression,
):
    app, client, probe, session, observed, calls, url, headers, body = compression
    history_url = f"/api/v1/sessions/{session}/messages"
    before = (await client.get(history_url)).json()["items"]
    response = await client.post(url, json=body, headers=headers)
    assert response.status_code == 200, response.text
    preview = response.json()["preview"]
    assert_design_schema("CompressionResult", response.json())
    assert preview["source_message_ids"] == [item["id"] for item in before[:2]]
    assert preview["usage"]["total_tokens"] is None
    assert preview["usage"]["source"] == "unavailable"
    assert len(calls) == 1
    assert (await client.post(url, json=body, headers=headers)).json() == response.json()
    assert len(calls) == 1
    assert (await client.get(f"/api/v1/sessions/{session}/context")).json() == observed
    applied = await client.post(
        url,
        json={**body, "action": "apply", "preview_id": preview["id"]},
        headers={**headers, "Idempotency-Key": "apply"},
    )
    assert applied.status_code == 200, applied.text
    assert_design_schema("CompressionResult", applied.json())
    assert applied.json()["context"]["kind"] == "projection"
    assert applied.json()["effective_at"] == "next_turn"
    assert (await client.get(history_url)).json()["items"] == before
    assert (await client.get(f"/api/v1/sessions/{session}/context")).json() == observed
    created = await create_turn(client, session, "later")
    await wait_status(client, created.json()["run_id"], {"succeeded"})
    actual = json.dumps(probe.requests[-1])
    assert "Retained original decision" in actual
    assert "ORIGINAL_REQUIREMENT" not in actual
    assert "RECENT_REQUIREMENT" in actual


async def test_persisted_preview_can_be_applied_after_service_recreation(compression):
    from zeekagent.application.manual_compression import ManualCompressionService

    app, client, _, _, _, calls, url, headers, body = compression
    preview = (await client.post(url, json=body, headers=headers)).json()["preview"]
    old = app.state.manual_compression
    app.state.manual_compression = ManualCompressionService(old.artifacts, old.resolver, old.model)
    request = {**body, "action": "apply", "preview_id": preview["id"]}
    first = await client.post(url, json=request, headers={**headers, "Idempotency-Key": "apply"})
    assert first.status_code == 200, first.text
    again = await client.post(
        url, json=request, headers={**headers, "Idempotency-Key": "another-apply"}
    )
    assert again.json() == first.json()
    assert len(calls) == 1


async def test_expired_preview_is_not_applied(compression, monkeypatch):
    from datetime import datetime, timedelta

    import zeekagent.application.manual_compression as implementation

    _, client, _, _, _, _, url, headers, body = compression
    preview = (await client.post(url, json=body, headers=headers)).json()["preview"]
    after = datetime.fromisoformat(preview["expires_at"]) + timedelta(seconds=1)
    monkeypatch.setattr(implementation, "utc_now", lambda: after)
    response = await client.post(
        url,
        json={**body, "action": "apply", "preview_id": preview["id"]},
        headers={**headers, "Idempotency-Key": "apply"},
    )
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "preview_expired"


@pytest.mark.parametrize("change", ["pin", "new_turn", "clear"])
async def test_applying_a_preview_rejects_changed_context(compression, change):
    _, client, _, session, _, _, url, headers, body = compression
    response = await client.post(url, json=body, headers=headers)
    assert response.status_code == 200, response.text
    preview = response.json()["preview"]
    if change == "pin":
        altered = await client.put(
            f"/api/v1/sessions/{session}/context/pins",
            json={"message_ids": [preview["source_message_ids"][0]]},
            headers={"If-Match": '"1"', "Idempotency-Key": "pin"},
        )
        assert altered.status_code == 200, altered.text
    elif change == "new_turn":
        created = await create_turn(client, session, "changed")
        await wait_status(client, created.json()["run_id"], {"succeeded"})
    else:
        altered = await client.post(
            f"/api/v1/sessions/{session}/context/clear",
            json={"expected_context_version": body["expected_context_version"]},
            headers={**headers, "Idempotency-Key": "clear"},
        )
        assert altered.status_code == 200, altered.text
    applied = await client.post(
        url,
        json={**body, "action": "apply", "preview_id": preview["id"]},
        headers={**headers, "Idempotency-Key": "apply"},
    )
    assert applied.status_code == 412, applied.text
