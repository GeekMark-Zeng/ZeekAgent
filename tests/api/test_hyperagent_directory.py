"""The global directory reads authorized workspace projections without creating project work."""

from sqlalchemy import event, func, select

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.session_seeds import seed_session
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.tables import list_snapshots
from zeekagent.domain.runs import TurnCreate


async def test_global_directory_pages_real_agents_without_reading_project_history_or_writing(
    app, client, tmp_path
):
    registered = {}
    for index in range(3):
        root = tmp_path / str(index) / "project"
        root.mkdir(parents=True)
        response = await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(root)},
            headers={"Idempotency-Key": f"workspace-{index}"},
        )
        assert response.status_code == 201
        workspace_id = response.json()["id"]
        session = await seed_session(
            client,
            json={"workspace_id": workspace_id, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": f"session-{index}"},
        )
        assert session.status_code == 201
        registered[workspace_id] = (str(root.resolve()), session.json()["id"])
    hidden = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "no-project"},
    )
    assert hidden.status_code == 201
    engine = app.state.connections.engine

    async def counts():
        async with engine.connect() as c:
            return [
                await c.scalar(select(func.count()).select_from(t))
                for t in (jobs, runs, list_snapshots)
            ]

    before = await counts()
    statements = []

    def observe(conn, cursor, statement, params, context, many):
        statements.append(statement.lower())

    event.listen(engine.sync_engine, "before_cursor_execute", observe)
    try:
        base = "/api/v1/hyperagent"
        page = await client.get(f"{base}/workspaces", params={"limit": 2})
        assert page.status_code == 200, page.text
        first = page.json()
        assert len(first["items"]) == 2 and first["next_cursor"]
        next_page = await client.get(
            f"{base}/workspaces", params={"limit": 2, "cursor": first["next_cursor"]}
        )
        assert next_page.status_code == 200
        second = next_page.json()
        assert second["next_cursor"] is None
        assert {row["id"]: row["root_path"] for row in first["items"] + second["items"]} == {
            key: data[0] for key, data in registered.items()
        }
        agents = (await client.get(f"{base}/agents")).json()["items"]
        assert {(row["workspace_id"], row["session_id"]) for row in agents} == {
            (key, data[1]) for key, data in registered.items()
        }
        assert all(row["run_id"] is None and row["run_status"] is None for row in agents)
        chosen = next(iter(registered))
        scoped = (await client.get(f"{base}/agents", params={"workspace_id": chosen})).json()
        assert [row["session_id"] for row in scoped["items"]] == [registered[chosen][1]]
        for path, params in [
            ("agents", {"cursor": first["next_cursor"]}),
            ("workspaces", {"cursor": first["next_cursor"], "query": "changed"}),
            ("workspaces", {"cursor": first["next_cursor"] + "x"}),
        ]:
            rejected = await client.get(f"{base}/{path}", params=params)
            assert rejected.status_code == 400
        filtered = await client.get(f"{base}/workspaces", params={"query": registered[chosen][0]})
        assert [row["id"] for row in filtered.json()["items"]] == [chosen]
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", observe)
    assert len(statements) > 0
    assert not any(
        word in statement
        for statement in statements
        for word in (
            "zeek_messages",
            "zeek_artifacts",
            "begin immediate",
            "insert into",
            "delete from",
            "update ",
        )
    )
    assert await counts() == before


async def test_archiving_a_workspace_hides_its_sessions_without_erasing_their_history(
    client, tmp_path
):
    root = tmp_path / "archived"
    root.mkdir()
    workspace = await client.post(
        "/api/v1/workspaces", json={"root_path": str(root)}, headers={"Idempotency-Key": "register"}
    )
    assert workspace.status_code == 201
    identity = workspace.json()["id"]
    session = await seed_session(
        client,
        json={"workspace_id": identity, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "session"},
    )
    assert session.status_code == 201
    response = await client.patch(
        f"/api/v1/workspaces/{identity}", json={"archived": True}, headers={"If-Match": '"1"'}
    )
    assert response.status_code == 200
    for kind in ("workspaces", "agents"):
        assert (await client.get(f"/api/v1/hyperagent/{kind}")).json()["items"] == []
    assert (await client.get("/api/v1/sessions/" + session.json()["id"])).status_code == 200


async def test_queued_work_is_visible_before_a_worker_claims_it(app, client, tmp_path):
    root = tmp_path / "queued-project"
    root.mkdir()
    registered = await client.post(
        "/api/v1/workspaces", json={"root_path": str(root)}, headers={"Idempotency-Key": "register"}
    )
    assert registered.status_code == 201
    session = await seed_session(
        client,
        json={"workspace_id": registered.json()["id"], "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "session"},
    )
    assert session.status_code == 201
    turn = TurnCreate.model_validate(
        {"input": {"content_blocks": [{"type": "text", "text": "Review the changes"}]}}
    )
    first = await app.state.runs.create_turn(session.json()["id"], turn, "first")
    await app.state.runs.create_turn(session.json()["id"], turn, "second")
    (row,) = (await client.get("/api/v1/hyperagent/agents")).json()["items"]
    assert row["run_status"] == "queued"
    assert row["run_id"] == first.body["run_id"]
