"""Select the newest visible execution with confirmed net file changes."""

import pytest
from sqlalchemy import select

from tests.api.contracts import assert_design_schema
from tests.api.test_change_views import app as app
from tests.api.test_change_views import client as client
from tests.api.test_change_views import record_effect, saved_file, task
from tests.session_seeds import seed_session
from zeekagent.adapters.storage.internal.persistence.event_log import EventScope
from zeekagent.adapters.storage.internal.persistence.tables import events
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import RunCancel, TurnCreate


async def next_run(app, session, run_id, key):
    run = await app.state.runs.get(run_id)
    await app.state.runs.cancel(
        run_id,
        RunCancel(expected_version=run.version, expected_generation=run.generation),
        run.version,
        "cancel-" + key,
    )
    result = await app.state.runs.create_turn(
        session["id"],
        TurnCreate(input=UserInput(content_blocks=[{"type": "text", "text": "Continue"}])),
        key,
    )
    return result.body["run_id"]


async def test_latest_changes_skips_readonly_reverted_and_private_only_runs(app, client, tmp_path):
    _, session, first = await task(app, client, tmp_path)
    saved = await saved_file(client, session, b"first task\n", "first")
    await record_effect(app, session, first, "effect-first", None, saved)
    second = await next_run(app, session, first, "second")
    third = await next_run(app, session, second, "third")
    await record_effect(app, session, third, "effect-add", None, saved)
    await record_effect(app, session, third, "effect-delete", saved, None)
    candidate = {**session, "working_copy_id": "private-candidate"}
    await record_effect(app, candidate, third, "effect-private", None, saved)
    response = await client.get(f"/api/v1/sessions/{session['id']}/file-changes")
    assert response.status_code == 200, response.text
    assert response.json()["run_id"] == first
    assert response.json()["files"][0]["path"] == "game.js"
    await record_effect(app, session, third, "effect-published", None, saved)
    newer = await client.get(f"/api/v1/sessions/{session['id']}/file-changes")
    assert newer.json()["run_id"] == third
    stale = await client.get(
        f"/api/v1/sessions/{session['id']}/file-changes",
        params={"offset": 1, "revision": response.json()["revision"]},
    )
    assert stale.status_code == 409


async def test_latest_changes_returns_null_when_no_task_changed_files(app, client, tmp_path):
    _, session, _ = await task(app, client, tmp_path)
    response = await client.get(f"/api/v1/sessions/{session['id']}/file-changes")
    assert response.status_code == 200, response.text
    assert response.json() is None


async def test_latest_changes_rejects_an_unknown_session(client):
    response = await client.get("/api/v1/sessions/missing/file-changes")
    assert response.status_code == 404


@pytest.mark.parametrize(
    "scope,expected", [("workspace", 1), ("candidate", 0), ("external", 0), ("foreign", 0)]
)
async def test_only_committed_workspace_file_effects_notify_their_session(
    app, client, tmp_path, scope, expected
):
    _, session, run_id = await task(app, client, tmp_path)
    run = await app.state.runs.claim("test-worker")
    assert run.id == run_id
    foreign_copy = None
    if scope == "foreign":
        other = await seed_session(
            client,
            json={"workspace_id": session["workspace_id"], "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "other-session"},
        )
        assert other.status_code == 201, other.text
        foreign_copy = other.json()["working_copy_id"]
    action = {
        "tool": "write_file",
        "kind": "external_file" if scope == "external" else "file",
        "changes": [
            {
                "path": "game.js",
                "before_state": None,
                "after_state": {
                    "kind": "file",
                    "digest": "sha256:" + "f" * 64,
                    "byte_length": 1,
                    "executable": False,
                },
            }
        ],
    }
    operation = await app.state.operations.register(
        "file-change",
        action,
        {"path": "game.js"},
        ExecutionContext(
            mode="trusted_local",
            working_copy_id=foreign_copy
            or ("candidate" if scope == "candidate" else session["working_copy_id"]),
        ),
        run_id=run_id,
        generation=run.generation,
    )
    lease = await app.state.operations.record_start(operation.id, operation.version)
    event_scope = EventScope(run_id=run_id)
    cursor = await app.state.events.start(event_scope, cursor=None, initial="tail")
    await app.state.operations.record_result(lease, "succeeded", {"written": True})
    await app.state.operations.record_result(lease, "succeeded", {"written": True})
    async with app.state.connections.business.engine.connect() as connection:
        notifications = list(
            await connection.scalars(
                select(events.c.payload_json).where(events.c.type == "files.changed")
            )
        )
    assert len(notifications) == expected
    if expected:
        assert notifications[0]["operation_id"] == operation.id
        page = await app.state.events.read(event_scope, cursor)
        notification = next(event for event in page.events if event.type == "files.changed")
        assert_design_schema("ServerEvent", notification.model_dump(mode="json"))
