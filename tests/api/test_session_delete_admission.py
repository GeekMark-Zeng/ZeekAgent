"""Deletion admission distinguishes retained ownership from live or uncertain work."""

from datetime import timedelta

import pytest
from sqlalchemy import func, insert, select

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_events import seed_run
from tests.api.test_resource_lifecycle import finish_delete
from zeekagent.adapters.storage.internal.persistence.agent_task_leases import TaskLeaseStore
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    admit_development,
    finish_development,
    get_development,
)
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_file_reservations,
)
from zeekagent.adapters.storage.internal.persistence.file_ownership import (
    activate_files,
    claim_files,
)
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import utc_now


async def paused_development(app, tmp_path):
    run = await seed_run(app)
    claimed = await app.state.runs.claim("deletion-test")
    await app.state.runs.finish(run.id, claimed.generation, "failed")
    database = app.state.connections.business
    async with database.transaction() as transaction:
        admission = await admit_development(
            transaction.connection,
            session_id=run.session_id,
            run_id=run.id,
        )
    repository = AgentTaskRepository(database, admission.development_id)
    task = await repository.create(
        "developer",
        AgentTaskContract(
            task="Implement the project",
            acceptance_criteria=["The project works"],
            writable_paths=["index.html", "game.js"],
            title="Focused task",
            purpose="implementation",
        ),
        run.id,
        run.generation,
    )
    task = await repository.change(task.id, task.revision, status="cancelled")
    root = tmp_path / "user-project"
    root.mkdir()
    (root / "index.html").write_text("Keep the user page", encoding="utf-8")
    (root / "game.js").write_text("Keep the user code", encoding="utf-8")
    async with database.transaction() as transaction:
        await claim_files(
            transaction.connection,
            admission.development_id,
            task.id,
            root,
            task.contract.writable_paths,
        )
        await finish_development(
            transaction.connection, admission.development_id, run.id, succeeded=False
        )
        assert (
            await get_development(transaction.connection, admission.development_id)
        ).status == "paused"
    return run, repository, task, root


async def request_delete(client, session_id, key="delete"):
    current = await client.get(f"/api/v1/sessions/{session_id}")
    return await client.delete(
        f"/api/v1/sessions/{session_id}",
        headers={"If-Match": current.headers["ETag"], "Idempotency-Key": key},
    )


async def assert_reservations_kept(app, client, run, development_id):
    assert (await client.get(f"/api/v1/sessions/{run.session_id}")).status_code == 200
    async with app.state.connections.business.engine.connect() as connection:
        assert (await get_development(connection, development_id)).status == "paused"
        assert (
            await connection.scalar(
                select(func.count())
                .select_from(development_file_reservations)
                .where(development_file_reservations.c.development_id == development_id)
            )
            == 2
        )


async def test_delete_abandons_settled_development_without_removing_project_files(
    app, client, tmp_path
):
    run, repository, task, root = await paused_development(app, tmp_path)
    response = await request_delete(client, run.session_id)
    assert response.status_code == 202, response.text
    async with app.state.connections.business.engine.connect() as connection:
        assert (await get_development(connection, task.development_id)).status == "cancelled"
        assert (
            await connection.scalar(select(func.count()).select_from(development_file_reservations))
            == 0
        )
    assert (await finish_delete(app)).status == "succeeded"
    assert (root / "index.html").read_text(encoding="utf-8") == "Keep the user page"
    assert (root / "game.js").read_text(encoding="utf-8") == "Keep the user code"
    assert (await client.get(f"/api/v1/sessions/{run.session_id}")).status_code == 404


async def test_multiple_active_file_leases_report_one_blocker_and_keep_all_reservations(
    app, client, tmp_path
):
    run, repository, task, root = await paused_development(app, tmp_path)
    async with app.state.connections.business.transaction() as transaction:
        await activate_files(
            transaction.connection, task.development_id, task.id, root, "invocation-active", 1
        )
    response = await request_delete(client, run.session_id)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["blocking_resources"] == [
        {"kind": "agent_task", "id": task.id, "status": "active_lease"}
    ]
    await assert_reservations_kept(app, client, run, task.development_id)


@pytest.mark.parametrize("status", ["queued", "running", "cancelling", "unknown"])
async def test_child_execution_state_blocks_deletion_after_parent_stopped(
    app, client, tmp_path, status
):
    run, repository, task, root = await paused_development(app, tmp_path)
    await repository.change(task.id, task.revision, status=status)
    response = await request_delete(client, run.session_id)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["blocking_resources"] == [
        {"kind": "agent_task", "id": task.id, "status": status}
    ]
    await assert_reservations_kept(app, client, run, task.development_id)


@pytest.mark.parametrize("expired", [False, True])
async def test_worker_lease_must_be_released_even_after_task_marked_cancelled(
    app, client, tmp_path, expired
):
    run, repository, task, root = await paused_development(app, tmp_path)
    leases = TaskLeaseStore(app.state.connections.business, "unfinished-worker")
    lease = await leases.acquire(task.id, now=utc_now() - timedelta(minutes=5) if expired else None)
    assert lease is not None
    response = await request_delete(client, run.session_id)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["blocking_resources"] == [
        {"kind": "agent_task", "id": task.id, "status": "active_worker"}
    ]
    await assert_reservations_kept(app, client, run, task.development_id)


async def test_unknown_effect_blocks_abandonment_without_releasing_stopped_task_files(
    app, client, tmp_path
):
    run, repository, task, root = await paused_development(app, tmp_path)
    accepted = await app.state.jobs.enqueue(
        "share",
        "/internal/share",
        "share-job",
        {},
        {"session_id": run.session_id},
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
    response = await request_delete(client, run.session_id)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["blocking_resources"] == [
        {"kind": "operation", "id": operation.id, "status": "unknown"}
    ]
    await assert_reservations_kept(app, client, run, task.development_id)


async def test_live_process_blocks_deletion_after_its_nested_session_job_finished(
    app, client, tmp_path
):
    run, repository, task, root = await paused_development(app, tmp_path)
    accepted = await app.state.jobs.enqueue(
        "share",
        "/internal/share",
        "process-job",
        {},
        {"capture": {"source_session_id": run.session_id}},
        recovery_policy="reconcile",
    )
    lease = await app.state.jobs.claim_next({"share"})
    context = ExecutionContext(mode="trusted_local")
    operation = await app.state.operations.register(
        "launch",
        {"program": "build"},
        {},
        context,
        job_id=accepted.body["job_id"],
    )
    effect = await app.state.operations.record_start(operation.id, operation.version)
    await app.state.operations.record_result(effect, "succeeded", {"started": True})
    await app.state.jobs.finish(lease, "failed")
    now = utc_now()
    process = Process(
        id="process-still-running",
        created_at=now,
        updated_at=now,
        run_id=None,
        job_id=accepted.body["job_id"],
        operation_id=operation.id,
        generation=None,
        execution_context=context,
        command_digest=operation.action_digest,
        status="running",
    )
    async with app.state.connections.business.transaction() as transaction:
        await transaction.connection.execute(
            insert(processes).values(
                id=process.id,
                version=1,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
                run_id=None,
                operation_id=operation.id,
                status=process.status,
                snapshot_json=process.model_dump(mode="json"),
            )
        )
    response = await request_delete(client, run.session_id)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["blocking_resources"] == [
        {"kind": "processes", "id": process.id, "status": "running"}
    ]
    await assert_reservations_kept(app, client, run, task.development_id)


async def test_accepted_deletion_replay_keeps_one_cleanup_job_and_blocks_new_work(
    app, client, tmp_path
):
    from zeekagent.domain.errors import ServiceError
    from zeekagent.domain.runs import TurnCreate

    run, repository, task, root = await paused_development(app, tmp_path)
    current = await client.get(f"/api/v1/sessions/{run.session_id}")
    headers = {"If-Match": current.headers["ETag"], "Idempotency-Key": "delete"}
    url = f"/api/v1/sessions/{run.session_id}"
    response = await client.delete(url, headers=headers)
    assert response.status_code == 202, response.text
    replay = await client.delete(url, headers=headers)
    assert replay.status_code == 202 and replay.json() == response.json()
    with pytest.raises(ServiceError) as rejected:
        await app.state.runs.create_turn(
            run.session_id,
            TurnCreate.model_validate(
                {"input": {"content_blocks": [{"type": "text", "text": "Continue work"}]}}
            ),
            "late-turn",
        )
    assert rejected.value.status_code == 404
    assert (await finish_delete(app)).id == response.json()["job_id"]
    assert await app.state.jobs.claim_next({"session_delete"}) is None
