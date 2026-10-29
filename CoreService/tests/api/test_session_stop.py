"""Session-wide stop settles resumable work without hiding history or deleting project files."""

import asyncio

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_events import seed_run
from tests.api.test_resource_lifecycle import finish_delete
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from tests.api.test_session_delete_admission import paused_development, request_delete
from zeekagent.domain.operations import ExecutionContext
from zeekagent.modules.storage.internal.persistence.development_repository import (
    activate_development_execution,
    admit_development,
)


async def pause(app):
    run = await seed_run(app)
    claimed = await app.state.runs.claim("paused-session")
    async with app.state.connections.business.transaction() as transaction:
        admission = await admit_development(
            transaction.connection,
            session_id=run.session_id,
            run_id=run.id,
        )
        await activate_development_execution(
            transaction.connection, admission.development_id, run.id, admission.execution_epoch
        )
    await app.state.runs.set_waiting(run.id, claimed.generation, "paused", "Runtime limit reached")
    return await app.state.runs.get(run.id)


async def stop(client, session_id, key="stop-session"):
    current = await client.get(f"/api/v1/sessions/{session_id}")
    return await client.post(
        f"/api/v1/sessions/{session_id}/stop",
        json={"expected_version": current.json()["version"]},
        headers={"If-Match": current.headers["ETag"], "Idempotency-Key": key},
    )


async def test_paused_execution_is_visible_and_stop_allows_safe_deletion(app, client, tmp_path):
    run = await pause(app)
    original = tmp_path / "game.js"
    original.write_text("const progress = 'keep';", encoding="utf-8")
    state = await client.get(f"/api/v1/sessions/{run.session_id}/activity")
    assert state.status_code == 200, state.text
    assert state.json()["can_delete"] is False
    assert {row["status"] for row in state.json()["resources"]} == {"paused"}
    stopped = await stop(client, run.session_id)
    assert stopped.status_code == 202, stopped.text
    assert (await app.state.runs.get(run.id)).status == "cancelled"
    assert (await client.get(f"/api/v1/sessions/{run.session_id}")).status_code == 200
    state = await client.get(f"/api/v1/sessions/{run.session_id}/activity")
    assert state.json()["can_delete"] is True
    assert (await request_delete(client, run.session_id)).status_code == 202
    assert (await finish_delete(app)).status == "succeeded"
    assert original.read_text(encoding="utf-8") == "const progress = 'keep';"


async def test_stopping_retains_unknown_effects_and_the_visible_session(app, client):
    run = await pause(app)
    job = await app.state.jobs.enqueue(
        "share",
        "/internal/share",
        "external-job",
        {},
        {"session_id": run.session_id},
        recovery_policy="reconcile",
    )
    lease = await app.state.jobs.claim_next({"share"})
    operation = await app.state.operations.register(
        "external-effect",
        {"action": "external"},
        {},
        ExecutionContext(mode="trusted_local"),
        job_id=job.body["job_id"],
    )
    effect = await app.state.operations.record_start(operation.id, operation.version)
    await app.state.operations.record_result(effect, "unknown", None)
    await app.state.jobs.finish(lease, "failed")
    assert (await stop(client, run.session_id)).status_code == 202
    state = (await client.get(f"/api/v1/sessions/{run.session_id}/activity")).json()
    assert state["can_delete"] is False
    assert any(
        row["id"] == operation.id and row["status"] == "unknown" for row in state["resources"]
    )
    assert (await request_delete(client, run.session_id)).status_code == 409
    assert (await client.get(f"/api/v1/sessions/{run.session_id}")).status_code == 200


async def test_stop_is_idempotent_and_cancels_queued_session_jobs_only(app, client):
    run = await pause(app)
    related = await app.state.jobs.enqueue(
        "share",
        "/internal/share",
        "related",
        {},
        {"source_session_id": run.session_id},
        recovery_policy="reconcile",
    )
    unrelated = await app.state.jobs.enqueue(
        "share",
        "/internal/share",
        "unrelated",
        {},
        {"source_session_id": "another-session"},
        recovery_policy="reconcile",
    )
    first = await stop(client, run.session_id)
    assert first.status_code == 202, first.text
    replay = await client.post(
        first.request.url, content=first.request.content, headers=first.request.headers
    )
    assert replay.json() == first.json()
    assert (await app.state.jobs.get(related.body["job_id"])).status == "cancelled"
    assert (await app.state.jobs.get(unrelated.body["job_id"])).status == "queued"


async def test_running_job_remains_visible_until_its_worker_has_released(app, client):
    from zeekagent.modules.service.internal.runtime.job_dispatcher import JobDispatcher, JobHandler

    run = await pause(app)
    started, stopping, released = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def execute(lease):
        started.set()
        try:
            await asyncio.Future()
        finally:
            stopping.set()
            await released.wait()

    dispatcher = JobDispatcher(app.state.jobs, {"share": JobHandler(execute)})
    job = await app.state.jobs.enqueue(
        "share",
        "/internal/share",
        "running-job",
        {},
        {"session_id": run.session_id},
        recovery_policy="restart",
    )
    await dispatcher.start()
    try:
        async with asyncio.timeout(5):
            await started.wait()
            result = await stop(client, run.session_id)
            dispatcher.notify()
            assert result.status_code == 202, result.text
            await stopping.wait()
            assert (await app.state.jobs.get(job.body["job_id"])).status == "cancelling"
            assert (await request_delete(client, run.session_id)).status_code == 409
            released.set()
            while True:
                changed = app.state.connections.business.events_committed
                if (await app.state.jobs.get(job.body["job_id"])).status != "cancelling":
                    break
                await changed.wait()
            assert (await app.state.jobs.get(job.body["job_id"])).status == "cancelled"
            assert (
                await request_delete(client, run.session_id, key="delete-stopped")
            ).status_code == 202
    finally:
        released.set()
        await dispatcher.stop()


async def test_new_work_after_stop_is_still_rejected_by_final_delete_check(app, client):
    from zeekagent.domain.runs import TurnCreate

    run = await pause(app)
    assert (await stop(client, run.session_id)).status_code == 202
    await app.state.runs.create_turn(
        run.session_id,
        TurnCreate.model_validate(
            {
                "input": {"content_blocks": [{"type": "text", "text": "New request"}]},
                "development_action": "continue",
                "development_id": run.development_id,
            }
        ),
        "new-work",
    )
    assert (await request_delete(client, run.session_id)).status_code == 409
    assert (await client.get(f"/api/v1/sessions/{run.session_id}")).status_code == 200


async def test_session_stop_interrupts_real_model_stream_before_deletion(running_service):
    app, client, probe, session_id = running_service
    probe.hold = True
    run = (await create_turn(client, session_id, "streaming")).json()
    async with asyncio.timeout(5):
        await probe.started.get()
    stopped = await stop(client, session_id)
    assert stopped.status_code == 202, stopped.text
    await wait_status(client, run["run_id"], {"cancelled"})
    assert probe.streams[0].closed
    assert len(probe.requests) == 1
    assert (await request_delete(client, session_id)).status_code == 202


async def test_stop_cancels_a_blocked_child_without_erasing_its_owned_files(app, client, tmp_path):
    run, repository, task, root = await paused_development(app, tmp_path)
    await repository.change(task.id, task.revision, status="blocked")
    state = (await client.get(f"/api/v1/sessions/{run.session_id}/activity")).json()
    assert any(row["id"] == task.id and row["status"] == "blocked" for row in state["resources"])
    assert (await stop(client, run.session_id)).status_code == 202
    assert (await repository.get(task.id)).status == "cancelled"
    assert (root / "index.html").read_text() == "Keep the user page"
    assert (root / "game.js").read_text() == "Keep the user code"


async def test_stop_does_not_claim_a_leased_child_has_finished(app, client, tmp_path):
    from zeekagent.modules.storage.internal.persistence.agent_task_leases import TaskLeaseStore

    run, repository, task, _ = await paused_development(app, tmp_path)
    task = await repository.change(task.id, task.revision, status="running")
    lease = await TaskLeaseStore(app.state.connections.business, "active-child").acquire(task.id)
    assert lease is not None
    result = await stop(client, run.session_id)
    assert result.status_code == 202, result.text
    assert (await repository.get(task.id)).status == "cancelling"
    assert any(row["status"] == "active_worker" for row in result.json()["resources"])
    assert (await request_delete(client, run.session_id)).status_code == 409
