"""Capture reservations, complete previews, and structural file application."""

import asyncio

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_changesets import finish_job, prepare_project, proposal
from tests.persistence.test_workspace_capture import init_git, native
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import TurnCreate


async def test_preview_has_downloadable_full_contents_and_text_diff(app, client, tmp_path):
    _, directory, copy = await prepare_project(app, client, tmp_path)
    (directory / "a").write_bytes(b"new-a")
    (directory / "binary").write_bytes(b"\x00\xff")
    _, files = await proposal(app, client, copy.id)
    text, binary = files
    assert (
        await client.get(f"/api/v1/artifacts/{text['before_artifact_id']}/content")
    ).content == b"old-a"
    assert (
        await client.get(f"/api/v1/artifacts/{text['after_artifact_id']}/content")
    ).content == b"new-a"
    diff = (await client.get(f"/api/v1/artifacts/{text['diff_artifact_id']}/content")).content
    assert b"-old-a" in diff and b"+new-a" in diff
    assert binary["diff_artifact_id"] is None
    assert binary["diff_omitted_reason"] == "binary"
    assert (
        await client.get(f"/api/v1/artifacts/{binary['after_artifact_id']}/content")
    ).content == b"\x00\xff"


async def test_capture_reservation_blocks_run_claim_and_replays_acceptance(app, client, tmp_path):
    from tests.api.test_working_copies import create_session, finish_copy

    root = tmp_path / "project"
    root.mkdir()
    session, _ = await create_session(client, root)
    await finish_copy(app)
    copy = await app.state.working_copies.get(session.json()["working_copy_id"])
    headers = {"If-Match": f'"{copy.version}"', "Idempotency-Key": "capture"}
    url = f"/api/v1/working-copies/{copy.id}/changesets"
    first = await client.post(url, json={}, headers=headers)
    assert first.status_code == 202, first.text
    assert (await client.post(url, json={}, headers=headers)).json() == first.json()
    await app.state.runs.create_turn(
        copy.session_id,
        TurnCreate(
            input=UserInput.model_validate({"content_blocks": [{"type": "text", "text": "hello"}]})
        ),
        "turn",
    )
    assert await app.state.runs.claim("worker") is None
    await finish_job(app, "changeset")
    claimed = await app.state.runs.claim("worker")
    assert claimed is not None
    current = await app.state.working_copies.get(copy.id)
    busy = await client.post(
        url, json={}, headers={"If-Match": f'"{current.version}"', "Idempotency-Key": "busy"}
    )
    assert busy.status_code == 409


async def test_git_proposals_include_untracked_empty_directories(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    init_git(root)
    (root / "file").write_bytes(b"old")
    native(root, "add", ".")
    native(root, "commit", "-m", "baseline")
    from pathlib import Path

    from tests.api.test_working_copies import create_session, finish_copy

    response, _ = await create_session(client, root)
    await finish_copy(app)
    copy = await app.state.working_copies.get(response.json()["working_copy_id"])
    (Path(copy.root_path) / "empty").mkdir()
    resource, files = await proposal(app, client, copy.id)
    assert [(item["path"], item["after_state"]["kind"]) for item in files] == [
        ("empty", "directory")
    ]
    assert await asyncio.to_thread((root / "empty").is_dir)


async def test_change_events_without_a_run_match_the_public_contract(app, client, tmp_path):
    from tests.api.contracts import assert_design_schema
    from zeekagent.adapters.storage.internal.persistence.event_log import EventScope

    _, directory, copy = await prepare_project(app, client, tmp_path)
    scope = EventScope(session_id=copy.session_id)
    cursor = await app.state.events.start(scope, cursor=None, initial="tail")
    (directory / "a").write_bytes(b"changed")
    resource, _ = await proposal(app, client, copy.id)
    batch = await app.state.events.read(scope, cursor)
    changes = [event for event in batch.events if event.type == "changeset.changed"]
    assert len(changes) == 1
    for event in changes:
        assert event.run_id is None
        assert_design_schema("ChangeSetEvent", event.model_dump(mode="json"))
