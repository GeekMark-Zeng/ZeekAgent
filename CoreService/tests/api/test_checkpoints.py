"""Checkpoint HTTP catalogs expose frozen owned metadata, never graph payloads."""

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from tests.session_seeds import seed_session


async def test_catalog_is_session_scoped_frozen_and_does_not_expose_state(running_service):
    app, client, probe, session_id = running_service
    accepted = await create_turn(client, session_id, "first", "Summarize the shop inventory.")
    first_run = accepted.json()["run_id"]
    await wait_status(client, first_run, {"succeeded"})
    path = f"/api/v1/sessions/{session_id}/checkpoints"
    response = await client.get(path, params={"limit": 1})
    assert response.status_code == 200, response.text
    first = response.json()
    assert first["items"][0]["source_run_id"] == first_run
    assert first["items"][0]["recoverable"] is True
    assert first["items"][0]["position"] == "complete"
    assert first["items"][0]["saved_at"]
    assert first["items"][0]["turn_number"] == 1
    assert first["items"][0]["task_excerpt"] == "Summarize the shop inventory."
    assert "messages" not in first["items"][0]
    assert "channel_values" not in first["items"][0]
    assert_design_schema("Checkpoint", first["items"][0])
    second_run = (await create_turn(client, session_id, "second")).json()["run_id"]
    await wait_status(client, second_run, {"succeeded"})
    identifiers = {first_run}
    positions = {first["items"][0]["position"]}
    cursor = first["next_cursor"]
    while cursor:
        page = (await client.get(path, params={"cursor": cursor})).json()
        identifiers.update(item["source_run_id"] for item in page["items"])
        positions.update(item.get("position") for item in page["items"])
        cursor = page["next_cursor"]
    assert identifiers == {first_run}
    assert len(positions - {None}) > 1
    fresh = (await client.get(path)).json()
    assert {item["source_run_id"] for item in fresh["items"]} == {first_run, second_run}
    other = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "other"},
    )
    isolated = await client.get(f"/api/v1/sessions/{other.json()['id']}/checkpoints")
    assert isolated.json()["items"] == []
    assert (await client.get("/api/v1/sessions/missing/checkpoints")).status_code == 404
