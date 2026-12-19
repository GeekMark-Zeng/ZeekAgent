"""The conversation window tracks retained history rather than a request's billing."""

import json

from tests.api.test_run_execution import wait_status
from tests.api.test_session_starts import body, wait_job
from tests.api.test_session_starts import start_service as start_service
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.resources import ContentBlock


async def started_window(service):
    app, client, controls, *_ = service
    started = (
        await client.post("/api/v1/sessions", json=body(), headers={"Idempotency-Key": "window"})
    ).json()
    await wait_status(client, started["run"]["run_id"], {"succeeded"})
    await wait_job(client, started["title_job_id"])
    return app, client, controls, started["session"]["id"], started["run"]["run_id"]


async def test_window_includes_completed_output_without_another_model_request(start_service):
    app, client, controls, session, run_id = await started_window(start_service)
    path = f"/api/v1/sessions/{session}/context/window"
    before = await client.get(path)
    assert before.status_code == 200, before.text
    observed = (await client.get(f"/api/v1/sessions/{session}/context")).json()
    calls = len(controls["calls"])
    run = await app.state.runs.get(run_id)
    async with app.state.connections.business.transaction() as transaction:
        await HistoryService(app.state.connections.business).record_message(
            transaction,
            session,
            "assistant",
            [ContentBlock(type="text", text="Retained implementation detail. " * 400)],
            turn_id=run.turn_id,
        )
    after = (await client.get(path)).json()
    assert after["estimated_input_tokens"] > before.json()["estimated_input_tokens"] + 1000
    assert after["conversation_tokens"] > before.json()["conversation_tokens"]
    assert after["input_capacity_tokens"] == (
        after["context_window_tokens"] - after["output_reserve_tokens"]
    )
    assert after["remaining_tokens"] == max(
        0,
        after["input_capacity_tokens"]
        - after["estimated_input_tokens"]
        - after["error_margin_tokens"],
    )
    assert after["compression_threshold_tokens"] == max(
        0,
        after["input_capacity_tokens"]
        - after["error_margin_tokens"]
        - after["expected_growth_tokens"],
    )
    assert "usage" not in after
    assert (await client.get(f"/api/v1/sessions/{session}/context")).json() == observed
    assert len(controls["calls"]) == calls


async def test_clear_removes_retained_history_from_window_without_deleting_messages(start_service):
    _, client, _, session, _ = await started_window(start_service)
    path = f"/api/v1/sessions/{session}"
    observed = (await client.get(path + "/context")).json()
    messages = (await client.get(path + "/messages")).json()["items"]
    cleared = await client.post(
        path + "/context/clear",
        json={"expected_context_version": observed["version"]},
        headers={"If-Match": f'"{observed["version"]}"', "Idempotency-Key": "clear-window"},
    )
    assert cleared.status_code == 200, cleared.text
    window = await client.get(path + "/context/window")
    assert window.status_code == 200, window.text
    assert window.json()["conversation_tokens"] == 0
    assert window.json()["context_epoch"] == observed["context_epoch"] + 1
    assert (await client.get(path + "/messages")).json()["items"] == messages


async def test_idle_window_uses_current_model_capacity_and_compression_setting(start_service):
    _, client, _, session, _ = await started_window(start_service)
    _, _, _, config, document = start_service
    document["settings"]["context"] = {"automatic_compression": False}
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile.update(context_window_tokens=100000, max_output_tokens=10000)
    config.write_text(json.dumps(document), encoding="utf-8")
    response = await client.get(f"/api/v1/sessions/{session}/context/window")
    assert response.status_code == 200, response.text
    assert response.json()["input_capacity_tokens"] == 90000
    assert response.json()["automatic_compression"] is False
    assert (await client.get("/api/v1/sessions/missing/context/window")).status_code == 404
