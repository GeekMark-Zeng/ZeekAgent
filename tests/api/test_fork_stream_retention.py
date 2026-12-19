"""Frozen fork prefixes survive streaming compaction and capture races."""

from tests.api.test_forks import app as app
from tests.api.test_forks import client as client
from tests.api.test_forks import finish_fork, fork, preview, record
from tests.api.test_working_copies import create_session, finish_copy
from tests.session_seeds import seed_session
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.resources import ContentBlock


async def advance(app, message, text, status="streaming"):
    async with app.state.connections.business.transaction() as transaction:
        return await HistoryService(app.state.connections.business).update_message(
            transaction,
            message.id,
            [ContentBlock(type="text", text=text)],
            status,
        )


async def test_preview_preserves_every_captured_streaming_prefix_after_concurrent_updates(
    app, client, monkeypatch
):
    source = (
        await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "source"},
        )
    ).json()
    first = await record(app, source["id"], "assistant", "Earlier partial", "streaming")
    selected = await record(app, source["id"], "assistant", "Selected partial", "streaming")
    prepare = app.state.fork_previews.prepare

    async def advance_after_capture(session_id, request):
        captured = await prepare(session_id, request)
        await advance(app, first, "Earlier completed answer", "completed")
        await advance(app, selected, "Selected completed answer", "completed")
        return captured

    monkeypatch.setattr(app.state.fork_previews, "prepare", advance_after_capture)
    prepared = await preview(client, source["id"], selected)
    await fork(client, source["id"], prepared)
    child = (await finish_fork(app)).result.session_id
    child_history = (await client.get(f"/api/v1/sessions/{child}/messages")).json()["items"]
    assert child_history == [first.model_dump(mode="json"), selected.model_dump(mode="json")]
    parent_history = (await client.get(f"/api/v1/sessions/{source['id']}/messages")).json()["items"]
    assert [message["content_blocks"][0]["text"] for message in parent_history] == [
        "Earlier completed answer",
        "Selected completed answer",
    ]


async def test_partial_fork_and_its_descendant_keep_the_original_version_after_stream_seals(
    app, client
):
    source = (
        await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "source"},
        )
    ).json()
    partial = await record(app, source["id"], "assistant", "Original partial", "streaming")
    prepared = await preview(client, source["id"], partial)
    await advance(app, partial, "Intermediate partial")
    await advance(app, partial, "Parent completed answer", "completed")
    await fork(client, source["id"], prepared)
    child = (await finish_fork(app)).result.session_id
    child_preview = await preview(client, child, partial, key="child-preview")
    await fork(client, child, child_preview, key="descendant")
    descendant = (await finish_fork(app)).result.session_id
    for session_id in (child, descendant):
        history = (await client.get(f"/api/v1/sessions/{session_id}/messages")).json()["items"]
        assert history == [partial.model_dump(mode="json")]
    current = (await client.get(f"/api/v1/messages/{partial.id}")).json()
    assert current["status"] == "completed"
    assert current["content_blocks"][0]["text"] == "Parent completed answer"


async def test_preview_keeps_the_captured_exact_file_boundary_when_stream_advances(
    app, client, tmp_path, monkeypatch
):
    root = tmp_path / "project"
    root.mkdir()
    (root / "file.txt").write_text("initial", encoding="utf-8")
    source, _ = await create_session(client, root)
    source = source.json()
    await finish_copy(app)
    partial = await record(app, source["id"], "assistant", "Visible partial", "streaming")
    prepare = app.state.fork_previews.prepare

    async def advance_after_capture(session_id, request):
        captured = await prepare(session_id, request)
        await advance(app, partial, "Later complete answer", "completed")
        return captured

    monkeypatch.setattr(app.state.fork_previews, "prepare", advance_after_capture)
    prepared = await preview(client, source["id"], partial)
    assert prepared["file_snapshot_ref"] is not None
    await fork(client, source["id"], prepared)
    child = (await finish_fork(app)).result.session_id
    monkeypatch.setattr(app.state.fork_previews, "prepare", prepare)
    inherited = await preview(client, child, partial, key="inherited-boundary")
    assert inherited["file_snapshot_ref"] == prepared["file_snapshot_ref"]
    assert any(
        boundary["at_requested_message"] and boundary["message_version"] == partial.version
        for boundary in inherited["available_snapshots"]
    )
