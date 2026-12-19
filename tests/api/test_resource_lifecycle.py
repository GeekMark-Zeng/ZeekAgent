"""Lifecycle contracts protect original files, shared history and deletion recovery."""

import asyncio
from pathlib import Path

import pytest
from sqlalchemy import (
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Table,
    func,
    insert,
    select,
    text,
)

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_artifacts import upload
from tests.api.test_events import seed_run
from tests.api.test_forks import finish_fork, fork, preview, record
from tests.api.test_working_copies import create_session, finish_copy
from tests.session_seeds import seed_session
from zeekagent.adapters.storage.api.tables import metadata
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
)
from zeekagent.adapters.storage.internal.persistence.event_log import EventScope
from zeekagent.adapters.storage.internal.persistence.execution_tables import (
    attempts,
    invocations,
    stream_fragments,
)
from zeekagent.adapters.storage.internal.persistence.maintenance_gate import MaintenanceGate
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.serialization import utc_now


async def seed(client, key="session"):
    response = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def remove(client, session_id, key="delete"):
    current = await client.get(f"/api/v1/sessions/{session_id}")
    response = await client.delete(
        f"/api/v1/sessions/{session_id}",
        headers={"If-Match": current.headers["ETag"], "Idempotency-Key": key},
    )
    assert response.status_code == 202, response.text
    return response


async def finish_delete(app):
    lease = await app.state.jobs.claim_next({"session_delete"})
    assert lease is not None
    result = await app.state.lifecycle.execute(lease)
    return await app.state.jobs.finish(
        lease, "succeeded", result=result, publish=app.state.lifecycle.publish
    )


async def test_session_cleanup_matches_the_whole_owner_key_when_sequences_overlap(app, client):
    first, second = (await seed(client, "first"))["id"], (await seed(client, "second"))["id"]
    parent = Table(
        "test_scoped_sequences",
        metadata,
        Column("session_id", String, ForeignKey("zeek_sessions.id"), primary_key=True),
        Column("sequence", Integer, primary_key=True),
    )
    child = Table(
        "test_scoped_samples",
        metadata,
        Column("sample", String, primary_key=True),
        Column("owner", String),
        Column("sequence", Integer),
        ForeignKeyConstraint(["owner", "sequence"], [parent.c.session_id, parent.c.sequence]),
    )
    db = app.state.connections.business
    try:
        async with db.transaction() as tx:
            await tx.connection.run_sync(parent.create)
            await tx.connection.run_sync(child.create)
            for owner in (first, second):
                await tx.connection.execute(insert(parent).values(session_id=owner, sequence=1))
                await tx.connection.execute(
                    insert(child).values(sample=owner, owner=owner, sequence=1)
                )
        await remove(client, first)
        assert (await finish_delete(app)).status == "succeeded"
        async with db.engine.connect() as connection:
            assert list(await connection.scalars(select(child.c.sample))) == [second]
            assert list(await connection.scalars(select(parent.c.session_id))) == [second]
    finally:
        metadata.remove(child)
        metadata.remove(parent)


async def test_workspace_archive_restores_and_blocks_new_work(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    source, _ = await create_session(client, root)
    await finish_copy(app)
    workspace_id = source.json()["workspace_id"]
    url = f"/api/v1/workspaces/{workspace_id}"
    archived = await client.patch(url, json={"archived": True}, headers={"If-Match": '"1"'})
    assert archived.status_code == 200, archived.text
    assert archived.json()["archived"] is True
    assert (await client.get("/api/v1/workspaces?archived=false")).json()["items"] == []
    assert len((await client.get("/api/v1/workspaces?archived=true")).json()["items"]) == 1
    from zeekagent.domain.errors import ServiceError
    from zeekagent.domain.runs import TurnCreate

    with pytest.raises(ServiceError) as error:
        await app.state.runs.create_turn(
            source.json()["id"],
            TurnCreate.model_validate(
                {"input": {"content_blocks": [{"type": "text", "text": "Hello"}]}}
            ),
            "turn",
        )
    assert error.value.status_code == 409
    restored = await client.patch(
        url, json={"archived": False}, headers={"If-Match": archived.headers["ETag"]}
    )
    assert restored.status_code == 200 and not restored.json()["archived"]


async def test_workspace_delete_is_logical_cascade_and_allows_reregister(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "original.txt").write_text("Keep original", encoding="utf-8")
    source, _ = await create_session(client, root)
    await finish_copy(app)
    session = source.json()
    message = await record(app, session["id"], text="retained logical content")
    url = f"/api/v1/workspaces/{session['workspace_id']}"
    headers = {"If-Match": '"1"', "Idempotency-Key": "delete-workspace"}
    deleted = await client.delete(url, headers=headers)
    assert deleted.status_code == 204 and deleted.content == b"", deleted.text
    assert (await client.delete(url, headers=headers)).status_code == 204
    for path in (
        url,
        f"/api/v1/sessions/{session['id']}",
        f"/api/v1/messages/{message.id}",
        f"/api/v1/working-copies/{session['working_copy_id']}",
    ):
        assert (await client.get(path)).status_code == 404, path
    assert (await client.get("/api/v1/sessions")).json()["items"] == []
    tombstones = (await client.get("/api/v1/sessions?deleted=true")).json()["items"]
    assert tombstones[0]["deleted_at"] and tombstones[0]["purged_at"] is None
    async with app.state.connections.business.engine.connect() as connection:
        assert (
            await connection.scalar(select(messages.c.id).where(messages.c.id == message.id))
            == message.id
        )
    assert (root / "original.txt").read_text(encoding="utf-8") == "Keep original"
    recreated = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "register-again"},
    )
    assert recreated.status_code == 201 and recreated.json()["id"] != session["workspace_id"]
    cleanup = await client.delete(
        f"/api/v1/sessions/{session['id']}",
        headers={"If-Match": f'"{tombstones[0]["version"]}"', "Idempotency-Key": "purge-child"},
    )
    assert cleanup.status_code == 202, cleanup.text
    assert (await finish_delete(app)).status == "succeeded"


async def test_delete_session_physically_removes_private_history_and_blocks_old_cursors(
    app, client
):
    session = await seed(client)
    message = await record(app, session["id"], text="Private cleanup text")
    await record(app, session["id"], text="Second private message")
    page = (await client.get(f"/api/v1/sessions/{session['id']}/messages?limit=1")).json()
    accepted = await remove(client, session["id"])
    assert (
        await client.get(
            f"/api/v1/sessions/{session['id']}/messages",
            params={"limit": 1, "cursor": page["next_cursor"]},
        )
    ).status_code == 404
    assert (await client.get("/api/v1/messages/search?query=Private")).json()["items"] == []
    completed = await finish_delete(app)
    assert completed.id == accepted.json()["job_id"]
    assert completed.result.deleted_messages == 2
    async with app.state.connections.business.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(messages)) == 0
        assert await connection.scalar(select(func.count()).select_from(message_versions)) == 0
        assert await connection.scalar(text("SELECT count(*) FROM zeek_message_search")) == 0
        assert (await connection.execute(text("PRAGMA foreign_key_check"))).all() == []
    assert (await client.get(f"/api/v1/messages/{message.id}")).status_code == 404
    tombstone = (await client.get("/api/v1/sessions?deleted=true")).json()["items"][0]
    assert tombstone["purged_at"] and tombstone["title"] == "Deleted session"
    assert (await client.get(f"/api/v1/jobs/{completed.id}")).json()["status"] == "succeeded"


async def test_purge_preserves_frozen_fork_version_and_shared_blob_until_last_session(app, client):
    source = await seed(client)
    artifact = (
        await upload(client, data=b"shared bytes", media="text/plain", session_id=source["id"])
    ).json()
    await record(app, source["id"], text="Read attachment")
    async with app.state.connections.business.transaction() as transaction:
        original = await HistoryService(app.state.connections.business).record_message(
            transaction,
            source["id"],
            "assistant",
            [ContentBlock(type="artifact", artifact_id=artifact["id"])],
            status="streaming",
        )
    prepared = await preview(client, source["id"], original)
    await fork(client, source["id"], prepared)
    child = (await finish_fork(app)).result.session_id
    async with app.state.connections.business.transaction() as transaction:
        await HistoryService(app.state.connections.business).update_message(
            transaction,
            original.id,
            [ContentBlock(type="text", text="Unshared changed version")],
            "completed",
        )
    await remove(client, source["id"])
    first = await finish_delete(app)
    assert first.result.retained_shared_messages == 2
    assert (await client.get(artifact["content_url"])).content == b"shared bytes"
    shared = (await client.get(f"/api/v1/messages/{original.id}")).json()
    assert shared["version"] == 1 and shared["content_blocks"][0]["artifact_id"] == artifact["id"]
    assert (await client.get(f"/api/v1/sessions/{child}/tree")).json()["root_session_id"] == child
    async with app.state.connections.business.engine.connect() as connection:
        assert list((await connection.execute(select(message_versions.c.version))).scalars()) == [
            1,
            1,
        ]
    await remove(client, child, key="delete-child")
    await finish_delete(app)
    assert (await client.get(f"/api/v1/messages/{original.id}")).status_code == 404
    assert (await client.get(artifact["content_url"])).status_code == 404
    assert not (app.state.settings.data_dir / "blobs" / artifact["digest"][7:]).exists()


async def test_cleanup_retries_same_journal_after_blob_cleanup_failure(
    app, client, tmp_path, monkeypatch
):
    root = tmp_path / "project"
    root.mkdir()
    source, _ = await create_session(client, root)
    await finish_copy(app)
    session = source.json()
    await record(app, session["id"])
    await remove(client, session["id"])
    lease = await app.state.jobs.claim_next({"session_delete"})
    original = app.state.artifacts.blobs.remove

    def fail(*args):
        raise OSError("Simulated file lock")

    monkeypatch.setattr(app.state.artifacts.blobs, "remove", fail)
    with pytest.raises(OSError, match="Simulated"):
        await app.state.lifecycle.execute(lease)
    await app.state.jobs.finish(lease, "failed")
    monkeypatch.setattr(app.state.artifacts.blobs, "remove", original)
    current = await app.state.jobs.get(lease.job.id)
    resumed = await client.post(
        f"/api/v1/jobs/{current.id}/resume",
        json={"expected_version": current.version},
        headers={"If-Match": f'"{current.version}"', "Idempotency-Key": "resume"},
    )
    assert resumed.status_code == 202, resumed.text
    assert (await finish_delete(app)).result.deleted_messages == 1
    assert tmp_path.is_dir()


async def test_workspace_deletion_rejects_queued_copy_and_stale_version(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    source, _ = await create_session(client, root)
    url = f"/api/v1/workspaces/{source.json()['workspace_id']}"
    headers = {"If-Match": '"1"', "Idempotency-Key": "delete"}
    assert (await client.delete(url)).status_code in {400, 428}
    blocked = await client.delete(url, headers=headers)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["details"]["blocking_resources"][0]["kind"] == "job"
    assert (await client.get(url)).json()["deleted_at"] is None
    await finish_copy(app)
    assert (await client.delete(url, headers={**headers, "If-Match": '"2"'})).status_code == 412


async def test_workspace_delete_can_complete_while_a_retired_session_waits_for_cleanup(
    app, client, tmp_path
):
    root = tmp_path / "project"
    root.mkdir()
    (root / "keep.txt").write_text("Keep the project", encoding="utf-8")
    response, _ = await create_session(client, root)
    await finish_copy(app)
    session = response.json()
    await remove(client, session["id"])
    deleted = await client.delete(
        f"/api/v1/workspaces/{session['workspace_id']}",
        headers={"If-Match": '"1"', "Idempotency-Key": "delete-retired-workspace"},
    )
    assert deleted.status_code == 204, deleted.text
    assert (await finish_delete(app)).status == "succeeded"
    assert (root / "keep.txt").read_text(encoding="utf-8") == "Keep the project"


async def test_retired_session_cleanup_does_not_hide_an_uncertain_workspace_effect(
    app, client, tmp_path
):
    from zeekagent.domain.operations import ExecutionContext

    root = tmp_path / "uncertain-project"
    root.mkdir()
    source, _ = await create_session(client, root)
    await finish_copy(app)
    session = source.json()
    accepted = await remove(client, session["id"])
    lease = await app.state.jobs.claim_next({"session_delete"})
    assert lease is not None and lease.job.id == accepted.json()["job_id"]
    operation = await app.state.operations.register(
        "publish",
        {"action": "external"},
        {},
        ExecutionContext(mode="trusted_local"),
        job_id=accepted.json()["job_id"],
    )
    effect = await app.state.operations.record_start(operation.id, operation.version)
    await app.state.operations.record_result(effect, "unknown", None)
    response = await client.delete(
        f"/api/v1/workspaces/{session['workspace_id']}",
        headers={"If-Match": '"1"', "Idempotency-Key": "delete-with-uncertain-effect"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["blocking_resources"] == [
        {"kind": "operation", "id": operation.id, "status": "unknown"},
    ]
    assert (await client.get(f"/api/v1/workspaces/{session['workspace_id']}")).status_code == 200


async def test_global_event_replay_excludes_deleted_session_content(app, client):
    source = await seed(client)
    await record(app, source["id"], text="No event replay")
    scope = EventScope()
    cursor = await app.state.events.start(scope, cursor=None, initial="replay")
    await remove(client, source["id"])
    events = (await app.state.events.read(scope, cursor)).events
    assert all(
        event.type == "configuration.changed"
        for event in events
        if event.session_id == source["id"]
    )


async def test_maintenance_waits_for_readers_and_blocks_new_publishers():
    gate = MaintenanceGate()
    order = []
    release = asyncio.Event()

    async def reader():
        async with gate.use():
            order.append("reader")
            await release.wait()

    async def cleaner():
        async with gate.reclaim():
            order.append("cleaner")

    async def publisher():
        async with gate.use():
            order.append("publisher")

    first = asyncio.create_task(reader())
    await asyncio.sleep(0)
    second = asyncio.create_task(cleaner())
    await asyncio.sleep(0)
    third = asyncio.create_task(publisher())
    await asyncio.sleep(0)
    assert order == ["reader"]
    # Cancellation/status requests must remain possible while reclamation waits.
    async with gate.use(control=True):
        assert order == ["reader"]
    release.set()
    await asyncio.gather(first, second, third)
    assert order == ["reader", "cleaner", "publisher"]


async def test_completed_run_purge_deletes_native_checkpoints_and_blocks_busy_run(app, client):
    from langgraph.checkpoint.base import empty_checkpoint

    from zeekagent.domain.runs import TurnCreate

    source = await seed(client)
    request = TurnCreate.model_validate(
        {"input": {"content_blocks": [{"type": "text", "text": "Stored checkpoint input"}]}}
    )
    accepted = await app.state.runs.create_turn(source["id"], request, "first-run")
    blocked = await client.delete(
        f"/api/v1/sessions/{source['id']}", headers={"If-Match": '"1"', "Idempotency-Key": "delete"}
    )
    assert blocked.status_code == 409, blocked.text
    run = await app.state.runs.claim("worker")
    saver = app.state.connections.saver
    configuration = {"configurable": {"thread_id": run.thread_id, "checkpoint_ns": ""}}
    saved = await saver.aput(
        configuration, empty_checkpoint(), {"source": "input", "step": -1, "parents": {}}, {}
    )
    await saver.aput_writes(saved, [("result", "Private tool result")], "task")
    from zeekagent.domain.runs import RunCancel

    await app.state.runs.cancel(
        run.id,
        RunCancel(expected_version=run.version, expected_generation=run.generation),
        run.version,
        "cancel",
    )
    await app.state.runs.finish(run.id, run.generation, "cancelled")
    await remove(client, source["id"])
    result = await finish_delete(app)
    assert result.result.deleted_messages == 1
    assert await saver.aget_tuple(configuration) is None
    assert (await client.get(f"/api/v1/runs/{accepted.body['run_id']}")).status_code == 404
    async with app.state.connections.business.engine.connect() as connection:
        assert (await connection.execute(text("PRAGMA foreign_key_check"))).all() == []
        assert (
            await connection.scalar(
                text("SELECT count(*) FROM writes WHERE thread_id=:id"), {"id": run.thread_id}
            )
            == 0
        )


async def test_deleted_creation_key_cannot_recreate_or_replay_private_input(app, client):
    source = await seed(client)
    await remove(client, source["id"])
    await finish_delete(app)
    replay = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "session"},
    )
    assert replay.status_code == 410
    assert (await client.get("/api/v1/sessions")).json()["items"] == []


async def test_cleanup_preserves_atomicity_across_batches_of_parent_and_child_attempts(app, client):
    run = await seed_run(app)
    claimed = await app.state.runs.claim("cleanup-test")
    await app.state.runs.finish(run.id, claimed.generation, "succeeded")
    now = utc_now().isoformat()
    database = app.state.connections.business
    async with database.transaction() as transaction:
        await transaction.connection.execute(
            insert(invocations).values(
                id="invocation-cleanup",
                run_id=run.id,
                ordinal=1,
                execution_key="cleanup",
                generation=run.generation,
                status="succeeded",
                snapshot_json={},
                created_at=now,
                updated_at=now,
            )
        )
        await transaction.connection.execute(
            insert(attempts),
            [
                dict(
                    id=f"attempt-{index:04d}",
                    run_id=run.id,
                    invocation_id="invocation-cleanup",
                    parent_attempt_id="attempt-0000" if index else None,
                    ordinal=index,
                    execution_key=f"step-{index}",
                    kind="model",
                    attempt_number=1,
                    status="succeeded",
                    snapshot_json={},
                    created_at=now,
                    updated_at=now,
                )
                for index in range(201)
            ],
        )
    accepted = await remove(client, run.session_id)
    completed = await finish_delete(app)
    assert completed.id == accepted.json()["job_id"] and completed.status == "succeeded"
    async with database.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(attempts)) == 0
        assert await connection.scalar(select(func.count()).select_from(invocations)) == 0
        assert await connection.scalar(text("PRAGMA foreign_keys")) == 1
        assert await connection.scalar(text("PRAGMA defer_foreign_keys")) == 0
        assert (await connection.execute(text("PRAGMA foreign_key_check"))).all() == []


async def test_cleanup_of_long_stream_history_keeps_configuration_queries_bounded(app, client):
    run = await seed_run(app)
    claimed = await app.state.runs.claim("cleanup-test")
    await app.state.runs.finish(run.id, claimed.generation, "succeeded")
    now = utc_now().isoformat()
    database = app.state.connections.business
    async with database.transaction() as transaction:
        await transaction.connection.execute(
            insert(invocations).values(
                id="invocation-stream",
                run_id=run.id,
                ordinal=1,
                execution_key="stream",
                generation=run.generation,
                status="succeeded",
                snapshot_json={},
                created_at=now,
                updated_at=now,
            )
        )
        await transaction.connection.execute(
            insert(attempts).values(
                id="attempt-stream",
                run_id=run.id,
                invocation_id="invocation-stream",
                ordinal=1,
                execution_key="stream",
                kind="model",
                attempt_number=1,
                status="succeeded",
                snapshot_json={},
                created_at=now,
                updated_at=now,
            )
        )
        await transaction.connection.execute(
            insert(stream_fragments),
            [
                {"attempt_id": "attempt-stream", "event_key": f"chunk:{n}", "digest": f"digest:{n}"}
                for n in range(17000)
            ],
        )
    await remove(client, run.session_id)
    completed = await finish_delete(app)
    assert completed.status == "succeeded"
    async with database.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(stream_fragments)) == 0
        assert (await connection.execute(text("PRAGMA foreign_key_check"))).all() == []


async def test_unknown_operation_prevents_purge_even_after_job_failed(app, client):
    from zeekagent.domain.operations import ExecutionContext

    source = await seed(client)
    accepted = await app.state.jobs.enqueue(
        "share",
        "/internal/share",
        "share-job",
        {},
        {"session_id": source["id"]},
        recovery_policy="reconcile",
    )
    job_id = accepted.body["job_id"]
    lease = await app.state.jobs.claim_next({"share"})
    operation = await app.state.operations.register(
        "publish",
        {"action": "gist"},
        {"target": "example"},
        ExecutionContext(mode="trusted_local"),
        job_id=job_id,
    )
    effect = await app.state.operations.record_start(operation.id, operation.version)
    await app.state.operations.record_result(effect, "unknown", None)
    await app.state.jobs.finish(lease, "failed")
    response = await client.delete(
        f"/api/v1/sessions/{source['id']}", headers={"If-Match": '"1"', "Idempotency-Key": "delete"}
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["blocking_resources"] == [
        {"kind": "operation", "id": operation.id, "status": "unknown"}
    ]
    assert (await client.get(f"/api/v1/sessions/{source['id']}")).status_code == 200


async def test_purge_removes_parent_tracking_but_preserves_workspace_and_shared_snapshot(
    app, client, tmp_path
):
    root = tmp_path / "project"
    root.mkdir()
    (root / "file.txt").write_text("Shared baseline", encoding="utf-8")
    response, _ = await create_session(client, root)
    parent = response.json()
    await finish_copy(app)
    copy = await app.state.working_copies.get(parent["working_copy_id"])
    message = await record(app, parent["id"])
    frozen = await preview(client, parent["id"], message)
    await fork(client, parent["id"], frozen)
    child = (await finish_fork(app)).result
    await remove(client, parent["id"])
    result = await finish_delete(app)
    assert result.result.deleted_working_copies == 1
    assert await asyncio.to_thread(Path(copy.root_path).exists)
    child_copy = await app.state.working_copies.get(child.working_copy_id)
    assert (Path(child_copy.root_path) / "file.txt").read_text(
        encoding="utf-8"
    ) == "Shared baseline"
    assert (root / "file.txt").read_text(encoding="utf-8") == "Shared baseline"
    again = await preview(client, child.session_id, message, key="child-preview")
    assert again["available_snapshot_ids"]


async def test_previous_cleanup_journal_does_not_pin_deduplicated_blob_forever(app, client):
    first = await seed(client, "first")
    second = await seed(client, "second")
    one = (
        await upload(
            client, data=b"Same bytes", media="text/plain", key="one", session_id=first["id"]
        )
    ).json()
    two = (
        await upload(
            client, data=b"Same bytes", media="text/plain", key="two", session_id=second["id"]
        )
    ).json()
    assert one["id"] != two["id"] and one["digest"] == two["digest"]
    await remove(client, first["id"], "delete-one")
    completed = await finish_delete(app)
    assert completed.result.deleted_artifacts == 1 and completed.result.deleted_blobs == 0
    assert (await client.get(two["content_url"])).content == b"Same bytes"
    await remove(client, second["id"], "delete-two")
    completed = await finish_delete(app)
    assert completed.result.deleted_artifacts == 1 and completed.result.deleted_blobs == 1
    assert not (app.state.settings.data_dir / "blobs" / two["digest"][7:]).exists()


async def test_workspace_only_unknown_operation_prevents_workspace_deletion(app, client, tmp_path):
    from zeekagent.domain.operations import ExecutionContext

    workspace = (
        await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(tmp_path)},
            headers={"Idempotency-Key": "workspace"},
        )
    ).json()
    accepted = await app.state.jobs.enqueue(
        "share",
        "/internal/share",
        "job",
        {},
        {"workspace_id": workspace["id"]},
        recovery_policy="reconcile",
    )
    lease = await app.state.jobs.claim_next({"share"})
    operation = await app.state.operations.register(
        "publish",
        {"action": "gist"},
        {},
        ExecutionContext(mode="trusted_local"),
        job_id=accepted.body["job_id"],
    )
    effect = await app.state.operations.record_start(operation.id, operation.version)
    await app.state.operations.record_result(effect, "unknown", None)
    await app.state.jobs.finish(lease, "failed")
    response = await client.delete(
        f"/api/v1/workspaces/{workspace['id']}",
        headers={"If-Match": '"1"', "Idempotency-Key": "delete"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["blocking_resources"] == [
        {"kind": "operation", "id": operation.id, "status": "unknown"}
    ]
