"""A projectless session can acquire one workspace without moving existing work."""

import pytest
from sqlalchemy import select

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_events import seed_run
from tests.api.test_forks import record
from tests.persistence.test_workspace_capture import init_git
from tests.session_seeds import seed_session
from zeekagent.adapters.storage.internal.persistence.run_tables import config_snapshots
from zeekagent.domain.runs import RunCancel


async def workspace(client, tmp_path, name="project"):
    root = tmp_path / name
    root.mkdir()
    (root / "original.txt").write_text("Keep project files intact.", encoding="utf-8")
    result = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": name},
    )
    assert result.status_code == 201, result.text
    return result.json()


async def test_workspace_registration_uses_the_project_not_an_inherited_git_directory(
    client, tmp_path, monkeypatch
):
    foreign = tmp_path / "other-repository"
    foreign.mkdir()
    init_git(foreign)
    monkeypatch.setenv("GIT_DIR", str(foreign / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path / "project"))
    registered = await workspace(client, tmp_path)
    assert registered["vcs_kind"] == "none"


async def attach(client, session, workspace_id):
    return await client.patch(
        f"/api/v1/sessions/{session['id']}",
        json={"workspace_id": workspace_id},
        headers={"If-Match": f'"{session["version"]}"'},
    )


async def test_projectless_session_attaches_workspace_without_replacing_history(
    app, client, tmp_path
):
    seeded = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local", "title": "Greeting"},
        headers={"Idempotency-Key": "session"},
    )
    session = seeded.json()
    message = await record(app, session["id"], text="Keep this greeting.")
    original = (await client.get(f"/api/v1/messages/{message.id}")).json()
    target = await workspace(client, tmp_path)
    response = await attach(client, session, target["id"])
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["id"] == session["id"]
    assert result["title"] == "Greeting"
    assert result["workspace_id"] == target["id"]
    assert result["working_copy_id"] is not None
    assert result["permission_level"] == session["permission_level"]
    assert (await client.get(f"/api/v1/messages/{message.id}")).json() == original
    assert (tmp_path / "project" / "original.txt").read_text() == "Keep project files intact."


async def test_workspace_binding_cannot_move_or_detach_a_session(client, tmp_path):
    seeded = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "session"},
    )
    first = await workspace(client, tmp_path)
    second = await workspace(client, tmp_path, "other")
    bound = await attach(client, seeded.json(), first["id"])
    assert bound.status_code == 200, bound.text
    assert (await attach(client, bound.json(), second["id"])).status_code == 409
    assert (await attach(client, bound.json(), None)).status_code == 422
    saved = await client.get(f"/api/v1/sessions/{seeded.json()['id']}")
    assert saved.json() == bound.json()


async def test_active_projectless_run_cannot_gain_workspace_permissions(app, client, tmp_path):
    run = await seed_run(app)
    session = (await client.get(f"/api/v1/sessions/{run.session_id}")).json()
    target = await workspace(client, tmp_path)
    async with app.state.connections.business.engine.connect() as connection:
        before = (await connection.execute(select(config_snapshots))).mappings().all()
    response = await attach(client, session, target["id"])
    assert response.status_code == 409, response.text
    assert "active" in response.json()["error"]["message"].lower()
    saved = (await client.get(f"/api/v1/sessions/{run.session_id}")).json()
    assert saved == session
    async with app.state.connections.business.engine.connect() as connection:
        after = (await connection.execute(select(config_snapshots))).mappings().all()
    assert after == before


async def test_attaching_after_a_run_finishes_preserves_its_frozen_configuration(
    app, client, tmp_path
):
    run = await seed_run(app)
    cancelled = await app.state.runs.cancel(
        run.id,
        RunCancel(expected_version=run.version, expected_generation=run.generation),
        run.version,
        "cancel",
    )
    assert cancelled.status_code == 202
    await app.state.runs.finish(run.id, run.generation, "cancelled")
    assert (await client.get(f"/api/v1/runs/{run.id}")).json()["status"] == "cancelled"
    session = (await client.get(f"/api/v1/sessions/{run.session_id}")).json()
    target = await workspace(client, tmp_path)
    async with app.state.connections.business.engine.connect() as connection:
        before = (await connection.execute(select(config_snapshots))).mappings().all()
    attached = await attach(client, session, target["id"])
    assert attached.status_code == 200, attached.text
    async with app.state.connections.business.engine.connect() as connection:
        after = (await connection.execute(select(config_snapshots))).mappings().all()
    assert before == after


@pytest.mark.parametrize("state", ["archived", "missing"])
async def test_unavailable_workspace_is_not_attached(client, tmp_path, state):
    seeded = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "session"},
    )
    target = await workspace(client, tmp_path)
    if state == "archived":
        response = await client.patch(
            f"/api/v1/workspaces/{target['id']}",
            json={"archived": True},
            headers={"If-Match": '"1"'},
        )
        assert response.status_code == 200
    else:
        (tmp_path / "project" / "original.txt").unlink()
        (tmp_path / "project").rmdir()
    response = await attach(client, seeded.json(), target["id"])
    assert response.status_code in {404, 409}, response.text
    saved = (await client.get(f"/api/v1/sessions/{seeded.json()['id']}")).json()
    assert saved["workspace_id"] is None
