"""Session history reads preserve pagination and inherited message visibility."""

from sqlalchemy import insert, select

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.session_seeds import seed_session
from zeekagent.adapters.storage.internal.persistence.conversation_tables import session_messages
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import RunCancel, TurnCreate


async def session(client, key):
    result = await seed_session(
        client,
        json={
            "workspace_id": None,
            "execution_mode": "trusted_local",
            "permission_level": "workspace_full",
        },
        headers={"Idempotency-Key": key},
    )
    assert result.status_code == 201, result.text
    return result.json()["id"]


async def run(app, identifier, key):
    accepted = await app.state.runs.create_turn(
        identifier,
        TurnCreate(input=UserInput(content_blocks=[{"type": "text", "text": key}])),
        key,
    )
    value = await app.state.runs.get(accepted.body["run_id"])
    await app.state.runs.cancel(
        value.id,
        RunCancel(expected_version=value.version, expected_generation=value.generation),
        value.version,
        "cancel-" + key,
    )
    await app.state.runs.finish(value.id, value.generation, "cancelled")
    return value


async def test_latest_turn_is_session_scoped_and_has_its_own_snapshot(app, client):
    owner = await session(client, "first")
    other = await session(client, "other")
    first = await run(app, owner, "first-turn")
    last = await run(app, owner, "last-turn")
    await run(app, other, "different-session")
    url = f"/api/v1/sessions/{owner}/turns"
    latest = (await client.get(url, params={"latest_only": True})).json()
    assert [row["id"] for row in latest["items"]] == [last.turn_id]
    assert latest["items"][0]["effective_run_id"] == last.id
    assert latest["next_cursor"] is None
    full = (await client.get(url, params={"limit": 1})).json()
    assert full["items"][0]["id"] == first.turn_id
    crossed = await client.get(url, params={"cursor": full["next_cursor"], "latest_only": True})
    assert crossed.status_code == 400
    await run(app, owner, "after-snapshot")
    snapshot = await client.get(
        url, params={"latest_only": True, "snapshot_cursor": latest["snapshot_cursor"]}
    )
    assert snapshot.json()["items"] == latest["items"]


async def test_session_runs_are_snapshot_paged_and_cursors_cannot_cross_sessions(app, client):
    first = await session(client, "first")
    second = await session(client, "second")
    a = await run(app, first, "a")
    b = await run(app, first, "b")
    await run(app, second, "private")
    url = f"/api/v1/sessions/{first}/runs"
    response = await client.get(url, params={"limit": 1})
    assert response.status_code == 200, response.text
    page = response.json()
    assert [item["id"] for item in page["items"]] == [a.id]
    await run(app, first, "later")
    tail = await client.get(url, params={"cursor": page["next_cursor"], "limit": 1})
    assert [item["id"] for item in tail.json()["items"]] == [b.id]
    assert tail.json()["next_cursor"] is None
    crossed = await client.get(
        f"/api/v1/sessions/{second}/runs", params={"cursor": page["next_cursor"], "limit": 1}
    )
    assert crossed.status_code == 400
    assert (await client.get("/api/v1/sessions/session_missing/runs")).status_code == 404


async def test_session_runs_include_only_the_parent_turns_visible_in_its_history(app, client):
    parent = await session(client, "parent")
    child = await session(client, "child")
    inherited = await run(app, parent, "inherited")
    await run(app, parent, "beyond-fork")
    async with app.state.connections.business.transaction() as tx:
        link = (
            (
                await tx.connection.execute(
                    select(session_messages)
                    .where(session_messages.c.session_id == parent)
                    .order_by(session_messages.c.ordinal)
                    .limit(1)
                )
            )
            .mappings()
            .one()
        )
        await tx.connection.execute(
            insert(session_messages).values(
                session_id=child,
                message_id=link["message_id"],
                ordinal=1,
                frozen_version=1,
            )
        )
    response = await client.get(f"/api/v1/sessions/{child}/runs")
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == [inherited.id]
