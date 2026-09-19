"""Fork APIs freeze visible history while sharing current workspace files."""

from pathlib import Path

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_working_copies import create_session, finish_copy
from tests.session_seeds import seed_session
from zeekagent.application.history import HistoryService
from zeekagent.domain.resources import ContentBlock


async def record(app, session_id, role="user", text="Original request", status="completed"):
    async with app.state.connections.business.transaction() as transaction:
        return await HistoryService(app.state.connections.business).record_message(
            transaction, session_id, role, [ContentBlock(type="text", text=text)], status=status
        )


async def preview(client, session_id, message, key="preview"):
    response = await client.post(
        f"/api/v1/sessions/{session_id}/fork-previews",
        json={"message_id": message.id, "expected_message_version": message.version},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    assert_design_schema("ForkPreview", response.json())
    return response.json()


async def fork(client, session_id, preview, snapshot=None, key="fork"):
    body = {
        "preview_id": preview["id"],
        "history_prefix_hash": preview["history_prefix_hash"],
        "file_snapshot_ref": snapshot,
    }
    response = await client.post(
        f"/api/v1/sessions/{session_id}/forks", json=body, headers={"Idempotency-Key": key}
    )
    assert response.status_code == 202, response.text
    return response.json(), body


async def finish_fork(app):
    lease = await app.state.jobs.claim_next({"fork"})
    assert lease is not None
    result = await app.state.forks.execute(lease)
    return await app.state.jobs.finish(lease, "succeeded", result=result)


async def test_workspace_free_fork_keeps_frozen_partial_history_and_excludes_future_messages(
    app, client
):
    source = (
        await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "source"},
        )
    ).json()
    user = await record(app, source["id"])
    partial = await record(app, source["id"], "assistant", "Visible partial", "streaming")
    prepared = await preview(client, source["id"], partial)
    assert prepared["projection_boundary"] == user.id
    assert partial.id in prepared["omitted_message_ids"]
    async with app.state.connections.business.transaction() as transaction:
        await HistoryService(app.state.connections.business).update_message(
            transaction,
            partial.id,
            [ContentBlock(type="text", text="Later completed answer")],
            "completed",
        )
    await record(app, source["id"], text="Future request")
    accepted, body = await fork(client, source["id"], prepared)
    child = (await finish_fork(app)).result.session_id
    history = (await client.get(f"/api/v1/sessions/{child}/messages")).json()["items"]
    assert len(history) == 2
    assert history[1]["version"] == 1 and history[1]["status"] == "streaming"
    assert history[1]["content_blocks"][0]["text"] == "Visible partial"
    replay = await client.post(
        f"/api/v1/sessions/{source['id']}/forks", json=body, headers={"Idempotency-Key": "fork"}
    )
    assert replay.json() == accepted
    tree = (await client.get(f"/api/v1/sessions/{child}/tree")).json()
    assert_design_schema("SessionTree", tree)
    assert tree["root_session_id"] == source["id"]
    assert {session["id"] for session in tree["sessions"]} == {source["id"], child}
    assert (
        next(session for session in tree["sessions"] if session["id"] == child)["active_run_id"]
        is None
    )


async def test_fork_shares_current_workspace_without_restoring_historical_files(
    app, client, tmp_path
):
    original = tmp_path / "project"
    original.mkdir()
    (original / "file.txt").write_text("selected content")
    source, _ = await create_session(client, original)
    source = source.json()
    await finish_copy(app)
    message = await record(app, source["id"])
    prepared = await preview(client, source["id"], message)
    assert prepared["file_snapshot_ref"] in prepared["available_snapshot_ids"]
    boundary = next(
        item
        for item in prepared["available_snapshots"]
        if item["snapshot_id"] == prepared["file_snapshot_ref"]
    )
    assert boundary["at_requested_message"] and boundary["message_id"] == message.id
    manifest = await client.get(boundary["content_url"])
    assert manifest.status_code == 200
    assert "file.txt" in {item["path"] for item in manifest.json()["files"]}
    source_copy = await app.state.working_copies.get(source["working_copy_id"])
    (Path(source_copy.root_path) / "file.txt").write_text("later source copy")
    (original / "file.txt").write_text("later original")
    rejected = await client.post(
        f"/api/v1/sessions/{source['id']}/forks",
        json={
            "preview_id": prepared["id"],
            "history_prefix_hash": prepared["history_prefix_hash"],
            "file_snapshot_ref": prepared["file_snapshot_ref"],
        },
        headers={"Idempotency-Key": "historical-file-restore"},
    )
    assert rejected.status_code == 422
    accepted, _ = await fork(client, source["id"], prepared)
    queued = await app.state.jobs.get(accepted["job_id"])
    assert queued.status == "queued"
    completed = await finish_fork(app)
    assert_design_schema("ForkJobResult", completed.result.model_dump(mode="json"))
    child_copy = await app.state.working_copies.get(completed.result.working_copy_id)
    assert child_copy.status == "ready" and child_copy.root_path == source_copy.root_path
    assert (Path(child_copy.root_path) / "file.txt").read_text() == "later original"
    assert (Path(source_copy.root_path) / "file.txt").read_text() == "later original"
    assert (original / "file.txt").read_text() == "later original"


@pytest.mark.parametrize("change", ["digest", "snapshot", "session"])
async def test_fork_rejects_changed_preview_inputs_and_source_configuration(app, client, change):
    source = (
        await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "source"},
        )
    ).json()
    message = await record(app, source["id"])
    prepared = await preview(client, source["id"], message)
    body = {
        "preview_id": prepared["id"],
        "history_prefix_hash": prepared["history_prefix_hash"],
        "file_snapshot_ref": None,
    }
    if change == "digest":
        body["history_prefix_hash"] = "sha256:" + "0" * 64
    elif change == "snapshot":
        body["file_snapshot_ref"] = "unrelated"
    else:
        response = await client.patch(
            f"/api/v1/sessions/{source['id']}",
            json={"title": "Changed"},
            headers={"If-Match": '"1"'},
        )
        assert response.status_code == 200, response.text
    response = await client.post(
        f"/api/v1/sessions/{source['id']}/forks", json=body, headers={"Idempotency-Key": "fork"}
    )
    assert response.status_code == {"digest": 409, "snapshot": 422, "session": 412}[change], (
        response.text
    )
    assert len((await client.get("/api/v1/sessions")).json()["items"]) == 1


async def test_unclosed_tool_group_stays_in_history_but_is_omitted_from_fork_input(app, client):
    source = (
        await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "source"},
        )
    ).json()
    user = await record(app, source["id"])
    async with app.state.connections.business.transaction() as transaction:
        call = await HistoryService(app.state.connections.business).record_message(
            transaction,
            source["id"],
            "assistant",
            [
                ContentBlock(
                    type="tool_call",
                    tool_name="read_file",
                    tool_call_id="open-call",
                    data={"arguments": {"path": "file.txt"}},
                )
            ],
        )
    prepared = await preview(client, source["id"], call)
    assert prepared["omitted_open_group_ids"] == [call.id]
    assert prepared["projection_boundary"] == user.id
    await fork(client, source["id"], prepared)
    child = (await finish_fork(app)).result.session_id
    history = (await client.get(f"/api/v1/sessions/{child}/messages")).json()["items"]
    assert history[-1]["id"] == call.id and history[-1]["content_blocks"][0]["type"] == "tool_call"


async def test_empty_effective_prefix_has_a_null_projection_boundary(app, client):
    source = (
        await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "source"},
        )
    ).json()
    system = await record(app, source["id"], "system", "Historical system data")
    prepared = await preview(client, source["id"], system)
    assert prepared["projection_boundary"] is None
    await fork(client, source["id"], prepared)
    result = (await finish_fork(app)).result
    assert result.projection_boundary is None
    assert_design_schema("ForkJobResult", result.model_dump(mode="json"))
