"""Fork previews expose uncertainty, expiration, and revocable grant inheritance."""

from datetime import timedelta

import pytest

from tests.api.test_forks import app as app
from tests.api.test_forks import client as client
from tests.api.test_forks import finish_fork, fork, preview, record
from tests.api.test_working_copies import create_session, finish_copy
from tests.session_seeds import seed_session
from zeekagent.application.grants import active_chain
from zeekagent.domain.approvals import ApprovalDecision
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.runs import TurnCreate
from zeekagent.domain.serialization import utc_now


async def test_running_file_effect_cannot_mislabel_an_old_snapshot_as_exact(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "file.txt").write_text("initial")
    source, _ = await create_session(client, root)
    source = source.json()
    await finish_copy(app)
    await app.state.runs.create_turn(
        source["id"],
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Change the file."}]}),
        "turn",
    )
    run = await app.state.runs.claim("effect")
    operation = await app.state.operations.register(
        "file-effect",
        {"tool": "write_file"},
        {"path": "file.txt"},
        ExecutionContext(mode="trusted_local", working_copy_id=source["working_copy_id"]),
        run_id=run.id,
        generation=run.generation,
    )
    await app.state.operations.record_start(operation.id, operation.version)
    message = await record(app, source["id"], "assistant", "The effect is still in flight.")
    prepared = await preview(client, source["id"], message)
    assert prepared["file_snapshot_ref"] is None
    assert prepared["available_snapshot_ids"]
    assert not any(item["at_requested_message"] for item in prepared["available_snapshots"])
    accepted, _ = await fork(client, source["id"], prepared, prepared["available_snapshot_ids"][0])
    child = (await finish_fork(app)).result.session_id
    assert child in accepted["links"]["session"]
    assert (await client.get(f"/api/v1/sessions/{child}")).json()["active_run_id"] is None


async def test_expired_fork_preview_is_not_silently_replaced(app, client, monkeypatch):
    source = (
        await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "source"},
        )
    ).json()
    prepared = await preview(client, source["id"], await record(app, source["id"]))
    import zeekagent.application.forks as module

    future = utc_now() + timedelta(days=1)
    monkeypatch.setattr(module, "utc_now", lambda: future)
    response = await client.post(
        f"/api/v1/sessions/{source['id']}/forks",
        json={
            "preview_id": prepared["id"],
            "history_prefix_hash": prepared["history_prefix_hash"],
            "file_snapshot_ref": None,
        },
        headers={"Idempotency-Key": "expired"},
    )
    assert response.status_code == 410 and response.json()["error"]["code"] == "preview_expired"


@pytest.mark.parametrize("copy_bound", [False, True])
async def test_network_grant_inheritance_preserves_environment_and_ancestor_revocation(
    app, client, copy_bound
):
    source = (
        await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "source"},
        )
    ).json()
    await app.state.runs.create_turn(
        source["id"],
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Read the documentation."}]}),
        "turn",
    )
    run = await app.state.runs.claim("grant")
    operation = await app.state.operations.register(
        "network",
        {"tool": "web_fetch", "url": "https://example.com/docs"},
        {"url": "https://example.com/docs"},
        ExecutionContext(mode="trusted_local", working_copy_id="old-copy" if copy_bound else None),
        run_id=run.id,
        generation=run.generation,
    )
    approval = await app.state.approvals.request(
        operation.id, high_risk=False, grant_scopes=("session",)
    )
    approved = await app.state.approvals.decide(
        approval.id,
        ApprovalDecision(
            expected_version=approval.request_version,
            action_digest=approval.action_digest,
            decision="approve",
            grant_scope="session",
        ),
        approval.version,
        "grant",
    )
    message = await record(app, source["id"])
    prepared = await preview(client, source["id"], message)
    await fork(client, source["id"], prepared)
    child = (await finish_fork(app)).result.session_id
    grants = await app.state.grants.list(scope="session", scope_id=child)
    assert len(grants.items) == (0 if copy_bound else 1)
    if not copy_bound:
        inherited = grants.items[0]
        assert inherited.source_grant_id == approved.body["grant_id"]
        async with app.state.connections.business.transaction() as transaction:
            assert await active_chain(transaction, inherited)
        await app.state.grants.revoke(approved.body["grant_id"], 1)
        async with app.state.connections.business.transaction() as transaction:
            assert not await active_chain(transaction, inherited)


async def test_boundaries_created_after_preview_are_not_added_to_the_child_history(
    app, client, tmp_path
):
    from sqlalchemy import select

    from zeekagent.application.file_snapshot_records import publish_snapshot
    from zeekagent.domain.file_snapshots import SnapshotBlob
    from zeekagent.persistence.fork_anchors import save_anchor
    from zeekagent.persistence.working_copy_tables import file_snapshots

    root = tmp_path / "project"
    root.mkdir()
    (root / "file.txt").write_text("initial")
    source, _ = await create_session(client, root)
    source = source.json()
    await finish_copy(app)
    message = await record(app, source["id"])
    prepared = await preview(client, source["id"], message)
    snapshot_id = prepared["file_snapshot_ref"]
    async with app.state.connections.business.transaction() as transaction:
        saved = await transaction.connection.scalar(
            select(file_snapshots.c.snapshot_json).where(file_snapshots.c.id == snapshot_id)
        )
        reference = SnapshotBlob.model_validate(saved["manifest"])
        await publish_snapshot(
            transaction,
            identifier="snapshot_later",
            workspace_id=source["workspace_id"],
            session_id=source["id"],
            job_id=None,
            reference=reference,
            manifest=app.state.working_copies.store.verify(reference),
            captured_at=utc_now(),
            owner_kind="session",
            owner_id=source["id"],
        )
        await save_anchor(
            transaction, session_id=source["id"], ordinal=1, snapshot_id="snapshot_later"
        )
    await fork(client, source["id"], prepared, snapshot_id)
    child = (await finish_fork(app)).result.session_id
    child_preview = await preview(client, child, message, key="child-preview")
    assert "snapshot_later" not in child_preview["available_snapshot_ids"]


async def test_fork_checks_the_snapshot_digest_before_creating_a_job(app, client, tmp_path):
    from sqlalchemy import select, update

    from zeekagent.persistence.working_copy_tables import file_snapshots

    root = tmp_path / "project"
    root.mkdir()
    (root / "file.txt").write_text("initial")
    source, _ = await create_session(client, root)
    source = source.json()
    await finish_copy(app)
    prepared = await preview(client, source["id"], await record(app, source["id"]))
    snapshot = prepared["file_snapshot_ref"]
    async with app.state.connections.business.transaction() as transaction:
        saved = await transaction.connection.scalar(
            select(file_snapshots.c.snapshot_json).where(file_snapshots.c.id == snapshot)
        )
        saved["manifest"]["digest"] = "sha256:" + "0" * 64
        await transaction.connection.execute(
            update(file_snapshots)
            .where(file_snapshots.c.id == snapshot)
            .values(snapshot_json=saved)
        )
    response = await client.post(
        f"/api/v1/sessions/{source['id']}/forks",
        json={
            "preview_id": prepared["id"],
            "history_prefix_hash": prepared["history_prefix_hash"],
            "file_snapshot_ref": snapshot,
        },
        headers={"Idempotency-Key": "fork"},
    )
    assert response.status_code == 409
    assert len((await client.get("/api/v1/sessions")).json()["items"]) == 1
