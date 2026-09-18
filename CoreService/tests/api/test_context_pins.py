"""Pins use their own CAS identity and do not manufacture observed model inputs."""

from tests.api.contracts import assert_design_schema
from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_forks import record
from tests.session_seeds import seed_session


async def session(client, key="session"):
    response = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 201
    return response.json()["id"]


async def test_pin_replace_has_independent_cas_and_preserves_unpin_history(app, client):
    identifier = await session(client)
    message = await record(app, identifier)
    path = f"/api/v1/sessions/{identifier}/context/pins"
    empty = await client.get(path)
    assert empty.status_code == 200
    assert empty.json()["message_ids"] == [] and empty.json()["estimated_tokens"] == 0
    assert_design_schema("ContextPins", empty.json())
    body = {"message_ids": [message.id]}
    headers = {"If-Match": empty.headers["ETag"], "Idempotency-Key": "pin"}
    accepted = await client.put(path, json=body, headers=headers)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["version"] == 2
    assert accepted.json()["message_ids"] == [message.id]
    assert accepted.json()["estimated_tokens"] > 0
    assert accepted.json()["message_sources"] == [
        {"id": message.id, "version": message.version, "digest": message.content_digest}
    ]
    assert (await client.put(path, json=body, headers=headers)).json() == accepted.json()
    assert (
        await client.put(
            path, json={"message_ids": []}, headers={**headers, "Idempotency-Key": "stale"}
        )
    ).status_code == 412
    assert (await client.get(f"/api/v1/sessions/{identifier}/context")).status_code == 404
    unpinned = await client.put(
        path,
        json={"message_ids": []},
        headers={"If-Match": accepted.headers["ETag"], "Idempotency-Key": "unpin"},
    )
    assert unpinned.status_code == 200
    assert unpinned.json()["message_ids"] == []
    assert (await client.get(f"/api/v1/messages/{message.id}")).json()[
        "content_digest"
    ] == message.content_digest


async def test_pins_reject_other_sessions_inactive_messages_and_open_tool_groups(app, client):
    from zeekagent.application.history import HistoryService
    from zeekagent.domain.resources import ContentBlock

    target, other = await session(client), await session(client, "other")
    foreign = await record(app, other)
    await record(app, target)
    inactive = await record(app, target, role="assistant", status="streaming")
    async with app.state.connections.business.transaction() as transaction:
        unclosed = await HistoryService(app.state.connections.business).record_message(
            transaction,
            target,
            "assistant",
            [
                ContentBlock(
                    type="tool_call",
                    tool_call_id="call",
                    tool_name="read_file",
                    data={"path": "file.txt"},
                )
            ],
        )
    path = f"/api/v1/sessions/{target}/context/pins"
    for message in (foreign, inactive, unclosed):
        response = await client.put(
            path,
            json={"message_ids": [message.id]},
            headers={"If-Match": '"1"', "Idempotency-Key": message.id},
        )
        assert response.status_code == 409, response.text
    assert (await client.get(path)).json()["version"] == 1


async def test_inherited_pin_reports_an_open_fork_group_as_excluded(app, client):
    from tests.api.test_forks import preview
    from zeekagent.application.history import HistoryService
    from zeekagent.domain.resources import ContentBlock

    identifier = await session(client)
    await record(app, identifier)
    async with app.state.connections.business.transaction() as transaction:
        history = HistoryService(app.state.connections.business)
        call = await history.record_message(
            transaction,
            identifier,
            "assistant",
            [
                ContentBlock(
                    type="tool_call",
                    tool_call_id="group",
                    tool_name="read_file",
                    data={"path": "file.txt"},
                )
            ],
        )
        result = await history.record_message(
            transaction,
            identifier,
            "tool",
            [ContentBlock(type="tool_result", tool_call_id="group", text="File result")],
        )
    pins = await client.put(
        f"/api/v1/sessions/{identifier}/context/pins",
        json={"message_ids": [result.id]},
        headers={"If-Match": '"1"', "Idempotency-Key": "pin-group"},
    )
    assert pins.status_code == 200
    boundary = await preview(client, identifier, call)
    fork = await client.post(
        f"/api/v1/sessions/{identifier}/forks",
        json={
            "preview_id": boundary["id"],
            "history_prefix_hash": boundary["history_prefix_hash"],
            "file_snapshot_ref": None,
        },
        headers={"Idempotency-Key": "fork"},
    )
    assert fork.status_code == 202, fork.text
    child = fork.json()["links"]["session"]
    inherited = await client.get(child + "/context/pins")
    assert inherited.status_code == 200, inherited.text
    assert inherited.json()["message_ids"] == []
    assert inherited.json()["excluded_message_ids"] == [call.id]
