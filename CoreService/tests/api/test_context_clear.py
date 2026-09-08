"""Clear separates future projections from immutable observations and complete history."""

import json

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service


async def test_clear_keeps_history_resets_pins_and_rejects_an_old_context_version(running_service):
    app, client, probe, session = running_service
    source = (await create_turn(client, session, "source", text="OLD_PRIVATE_CONTEXT")).json()
    await wait_status(client, source["run_id"], {"succeeded"})
    path = f"/api/v1/sessions/{session}"
    before = (await client.get(path + "/messages")).json()["items"]
    pinned = await client.put(
        path + "/context/pins",
        json={"message_ids": [before[0]["id"]]},
        headers={"If-Match": '"1"', "Idempotency-Key": "pin"},
    )
    assert pinned.status_code == 200
    observed = (await client.get(path + "/context")).json()
    body = {"expected_context_version": observed["version"]}
    headers = {"If-Match": f'"{observed["version"]}"', "Idempotency-Key": "clear"}
    response = await client.post(path + "/context/clear", json=body, headers=headers)
    assert response.status_code == 200, response.text
    assert_design_schema("ContextClearResult", response.json())
    projection = response.json()["context"]
    assert projection["kind"] == "projection"
    assert projection["context_epoch"] == observed["context_epoch"] + 1
    assert projection["message_ids"] == [] and projection["attempt_id"] is None
    assert response.json()["effective_at"] == "now"
    assert (await client.get(path + "/context")).status_code == 404
    assert (await client.get(path + "/context/pins")).json()["message_ids"] == []
    assert (await client.get(path + "/messages")).json()["items"] == before
    assert (
        await client.post(path + "/context/clear", json=body, headers=headers)
    ).json() == response.json()
    next_run = (await create_turn(client, session, "new", text="NEW_CONTEXT")).json()
    await wait_status(client, next_run["run_id"], {"succeeded"})
    assert "OLD_PRIVATE_CONTEXT" not in json.dumps(probe.requests[-1])
    current = (await client.get(path + "/context")).json()
    assert current["kind"] == "observed" and current["version"] > projection["version"]
    assert (
        await client.post(
            path + "/context/clear",
            json=body,
            headers={**headers, "Idempotency-Key": "stale-clear"},
        )
    ).status_code == 412
