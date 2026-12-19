"""Task identity and explicit abandonment are visible and versioned API operations."""

from sqlalchemy import func, select

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_resource_lifecycle import finish_delete, remove
from tests.session_seeds import seed_session
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    activate_development_execution,
    admit_development,
    finish_development,
)
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_file_reservations,
    developments,
)
from zeekagent.adapters.storage.internal.persistence.file_ownership import claim_files
from zeekagent.adapters.storage.internal.persistence.file_ownership_tables import file_ownership


async def test_development_list_and_explicit_settled_abandonment(app, client):
    session = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "development-session"},
    )
    session_id = session.json()["id"]
    store = app.state.connections.business
    async with store.transaction() as transaction:
        admitted = await admit_development(
            transaction.connection,
            session_id=session_id,
            run_id="visible-task-run",
            text="Implement keyboard movement",
        )
        await activate_development_execution(
            transaction.connection,
            admitted.development_id,
            "visible-task-run",
            admitted.execution_epoch,
        )
    url = f"/api/v1/sessions/{session_id}/developments"
    listed = await client.get(url)
    assert listed.status_code == 200, listed.text
    (task,) = listed.json()["items"]
    assert task["id"] == admitted.development_id and task["goal"] == "Implement keyboard movement"
    endpoint = f"/api/v1/developments/{task['id']}/abandon"
    blocked = await client.post(
        endpoint,
        json={},
        headers={"If-Match": f'"{task["revision"]}"', "Idempotency-Key": "active-abandon"},
    )
    assert blocked.status_code == 409
    async with store.transaction() as transaction:
        await finish_development(
            transaction.connection, admitted.development_id, "visible-task-run", succeeded=False
        )
    (task,) = (await client.get(url)).json()["items"]
    headers = {"If-Match": f'"{task["revision"]}"', "Idempotency-Key": "settled-abandon"}
    response = await client.post(endpoint, json={}, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"
    assert (await client.post(endpoint, json={}, headers=headers)).json() == response.json()
    assert (await client.get("/api/v1/sessions/missing/developments")).status_code == 404


async def test_session_purge_waits_for_occupancy_then_removes_all_independent_task_records(
    app, client, tmp_path
):
    response = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "purge-development"},
    )
    session_id = response.json()["id"]
    root = tmp_path / "user-project"
    root.mkdir()
    (root / "source.txt").write_text("Keep user data", encoding="utf-8")
    store = app.state.connections.business
    async with store.transaction() as transaction:
        task = await admit_development(
            transaction.connection,
            session_id=session_id,
            run_id="purge-run",
            text="Implement controls",
        )
        await activate_development_execution(
            transaction.connection, task.development_id, "purge-run", task.execution_epoch
        )
        await claim_files(
            transaction.connection, task.development_id, "original-owner", root, ["source.txt"]
        )
    current = await client.get(f"/api/v1/sessions/{session_id}")
    blocked = await client.delete(
        f"/api/v1/sessions/{session_id}",
        headers={"If-Match": current.headers["ETag"], "Idempotency-Key": "busy-purge"},
    )
    assert blocked.status_code == 409
    async with store.transaction() as transaction:
        await finish_development(
            transaction.connection, task.development_id, "purge-run", succeeded=True
        )
    await remove(client, session_id)
    await finish_delete(app)
    async with store.engine.connect() as connection:
        for table in (developments, development_file_reservations, file_ownership):
            assert await connection.scalar(select(func.count()).select_from(table)) == 0
    assert (root / "source.txt").read_text(encoding="utf-8") == "Keep user data"
