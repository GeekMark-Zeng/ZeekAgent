"""Workspace health and explicit directory reassociation preserve conversation ownership."""

from pathlib import Path

import pytest
from sqlalchemy import func, select

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_session_starts import start_service as start_service
from tests.api.test_working_copies import create_session, finish_copy
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.conversation_tables import turns
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import TurnCreate
from zeekagent.domain.session_starts import SessionFromMessage


async def test_missing_directory_keeps_history_and_rejects_a_new_turn(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    response, _ = await create_session(client, root)
    await finish_copy(app)
    session = response.json()
    history = HistoryService(app.state.connections.business)
    async with app.state.connections.business.transaction() as transaction:
        saved = await history.record_message(
            transaction,
            session["id"],
            "assistant",
            [ContentBlock(type="text", text="Previous work")],
        )
    path = f"/api/v1/workspaces/{session['workspace_id']}/availability"
    assert (await client.get(path)).json()["status"] == "available"
    root.rename(tmp_path / "moved")
    missing = await client.get(path)
    assert missing.status_code == 200
    assert missing.json()["status"] == "missing"
    assert missing.json()["root_path"] == str(root)
    assert (await client.get(f"/api/v1/messages/{saved.id}")).status_code == 200
    with pytest.raises(ServiceError) as rejected:
        await app.state.runs.create_turn(
            session["id"],
            TurnCreate(input={"content_blocks": [{"type": "text", "text": "Continue"}]}),
            "missing-turn",
        )
    assert rejected.value.status_code == 409
    async with app.state.connections.business.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(turns)) == 0


async def test_reassociation_retains_session_and_redirects_file_binding(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "main.py").write_text("original", encoding="utf-8")
    response, _ = await create_session(client, root)
    await finish_copy(app)
    session = response.json()
    moved = tmp_path / "moved"
    root.rename(moved)
    path = f"/api/v1/workspaces/{session['workspace_id']}"
    original = (await client.get(path)).json()
    headers = {"If-Match": f'"{original["version"]}"', "Idempotency-Key": "reassociate"}
    updated = await client.post(
        path + "/reassociate", json={"root_path": str(moved)}, headers=headers
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["id"] == original["id"]
    assert updated.json()["root_path"] == str(moved)
    assert (await client.get(path + "/availability")).json()["status"] == "available"
    retained = (await client.get(f"/api/v1/sessions/{session['id']}")).json()
    assert retained["workspace_id"] == session["workspace_id"]
    binding = await app.state.working_copies.get(retained["working_copy_id"])
    assert binding.storage_mode == "workspace" and Path(binding.root_path) == moved
    await app.state.working_copies.prepare_session(
        await ResourceService(app.state.connections.business).get_session(session["id"])
    )
    assert (moved / "main.py").read_text() == "original"
    replay = await client.post(
        path + "/reassociate", json={"root_path": str(moved)}, headers=headers
    )
    assert replay.json() == updated.json()
    assert not root.exists()


@pytest.mark.parametrize("conflict", ["version", "registered", "registered-moved", "active"])
async def test_reassociation_rejects_conflicts_without_changing_the_root(
    app, client, tmp_path, conflict
):
    root = tmp_path / "project"
    root.mkdir()
    response, _ = await create_session(client, root)
    await finish_copy(app)
    session = response.json()
    target = tmp_path / "target"
    target.mkdir()
    path = f"/api/v1/workspaces/{session['workspace_id']}"
    before = (await client.get(path)).json()
    if conflict in {"registered", "registered-moved"}:
        await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(target)},
            headers={"Idempotency-Key": "other"},
        )
        if conflict == "registered-moved":
            target = target.rename(tmp_path / "moved-target")
    elif conflict == "active":
        async with app.state.connections.business.transaction() as transaction:
            await app.state.jobs.enqueue_in_transaction(
                transaction,
                "workspace_export",
                {"workspace_id": session["workspace_id"]},
                recovery_policy="restart",
            )
    response = await client.post(
        path + "/reassociate",
        json={"root_path": str(target)},
        headers={
            "If-Match": '"99"' if conflict == "version" else f'"{before["version"]}"',
            "Idempotency-Key": "change",
        },
    )
    assert response.status_code == (412 if conflict == "version" else 409), response.text
    assert (await client.get(path)).json() == before


async def test_recreated_directory_is_reported_as_changed(client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    registered = await client.post(
        "/api/v1/workspaces", json={"root_path": str(root)}, headers={"Idempotency-Key": "root"}
    )
    root.rename(tmp_path / "original")
    root.mkdir()
    response = await client.get(f"/api/v1/workspaces/{registered.json()['id']}/availability")
    assert response.status_code == 200
    assert response.json()["status"] == "changed"


async def test_missing_directory_rejects_first_message_before_session_creation(
    app, client, tmp_path
):
    root = tmp_path / "new-project"
    root.mkdir()
    registered = await client.post(
        "/api/v1/workspaces", json={"root_path": str(root)}, headers={"Idempotency-Key": "root"}
    )
    root.rename(tmp_path / "moved")
    with pytest.raises(ServiceError) as rejected:
        await app.state.session_starts.create(
            SessionFromMessage(
                workspace_id=registered.json()["id"],
                execution_mode="trusted_local",
                input={"content_blocks": [{"type": "text", "text": "Start"}]},
            ),
            "first",
        )
    assert rejected.value.status_code == 409
    assert (await client.get("/api/v1/sessions")).json()["items"] == []


async def test_reassociation_during_first_message_preparation_requires_resubmission(
    start_service, tmp_path, monkeypatch
):
    app, client, *_ = start_service
    root, target = tmp_path / "project", tmp_path / "target"
    root.mkdir()
    target.mkdir()
    workspace = (
        await client.post(
            "/api/v1/workspaces", json={"root_path": str(root)}, headers={"Idempotency-Key": "root"}
        )
    ).json()
    prepare = app.state.session_starts.resolver.prepare

    async def change_directory(*args, **kwargs):
        configuration = await prepare(*args, **kwargs)
        changed = await client.post(
            f"/api/v1/workspaces/{workspace['id']}/reassociate",
            json={"root_path": str(target)},
            headers={"Idempotency-Key": "change", "If-Match": '"1"'},
        )
        assert changed.status_code == 200, changed.text
        return configuration

    monkeypatch.setattr(app.state.session_starts.resolver, "prepare", change_directory)
    response = await client.post(
        "/api/v1/sessions",
        json={
            "workspace_id": workspace["id"],
            "execution_mode": "trusted_local",
            "input": {"content_blocks": [{"type": "text", "text": "Start"}]},
        },
        headers={"Idempotency-Key": "first"},
    )
    assert response.status_code == 409, response.text
    assert (await client.get("/api/v1/sessions")).json()["items"] == []


@pytest.mark.parametrize(
    ("failure", "status"), [(PermissionError, "inaccessible"), (OSError, "unknown")]
)
async def test_inconclusive_access_is_not_reported_as_deleted(
    client, tmp_path, monkeypatch, failure, status
):
    import os

    root = tmp_path / "project"
    root.mkdir()
    registered = await client.post(
        "/api/v1/workspaces", json={"root_path": str(root)}, headers={"Idempotency-Key": "root"}
    )
    original = os.scandir

    def inspect(path):
        if path == root:
            raise failure("Unavailable for this check")
        return original(path)

    monkeypatch.setattr(os, "scandir", inspect)
    response = await client.get(f"/api/v1/workspaces/{registered.json()['id']}/availability")
    assert response.status_code == 200
    assert response.json()["status"] == status
