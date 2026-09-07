"""Copy preparation is durable, idempotent, and gates execution until ready."""

import asyncio
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from tests.api.contracts import assert_design_schema
from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from zeekagent.api.app import create_app
from zeekagent.application.working_copies import owned_thread
from zeekagent.config import AppSettings
from zeekagent.domain.jobs import JobResume
from zeekagent.persistence.operation_tables import retention_pins
from zeekagent.persistence.working_copy_tables import file_snapshots
from zeekagent.persistence.workspace_git import CaptureControl
from zeekagent.runtime.job_dispatcher import JobDispatcher, JobHandler


async def create_session(client, root: Path, key="session", mode="build"):
    workspace = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "workspace"},
    )
    assert workspace.status_code == 201, workspace.text
    request = {
        "workspace_id": workspace.json()["id"],
        "execution_mode": "trusted_local",
        "mode": mode,
    }
    response = await client.post("/api/v1/sessions", json=request, headers={"Idempotency-Key": key})
    assert response.status_code == 201, response.text
    return response, request


async def finish_copy(app):
    lease = await app.state.jobs.claim_next({"working_copy"})
    assert lease is not None
    result = await app.state.working_copies.execute(lease)
    return await app.state.jobs.finish(lease, "succeeded", result=result)


async def test_session_acceptance_is_idempotent_and_plan_copy_uses_background_capture(
    app, client, tmp_path
):
    root = tmp_path / "project"
    root.mkdir()
    (root / "file").write_text("at acceptance")
    response, request = await create_session(client, root, mode="plan")
    replay = await client.post(
        "/api/v1/sessions", json=request, headers={"Idempotency-Key": "session"}
    )
    assert replay.json() == response.json()
    copy_id = response.json()["working_copy_id"]
    copy = (await client.get(f"/api/v1/working-copies/{copy_id}")).json()
    assert_design_schema("WorkingCopy", copy)
    assert copy["status"] == "preparing"
    assert copy["captured_at"] is None
    assert not await asyncio.to_thread(Path(copy["root_path"]).exists)
    (root / "file").write_text("at capture")
    job = await finish_copy(app)
    assert_design_schema("Job", job.model_dump(mode="json"))
    assert job.id == copy["job_id"]
    assert await app.state.jobs.claim_next({"working_copy"}) is None
    ready = (await client.get(f"/api/v1/working-copies/{copy_id}")).json()
    assert ready["status"] == "ready"
    assert ready["captured_at"] is not None
    assert Path(ready["root_path"]).is_relative_to(app.state.settings.data_dir)
    assert (Path(ready["root_path"]) / "file").read_text() == "at capture"
    (Path(ready["root_path"]) / "file").write_text("independent")
    assert (root / "file").read_text() == "at capture"
    async with app.state.connections.business.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(file_snapshots)) == 1
        assert (
            await connection.scalar(
                select(func.count())
                .select_from(retention_pins)
                .where(retention_pins.c.owner_id == ready["base_snapshot_id"])
            )
            == 2
        )


async def test_run_stays_queued_until_its_working_copy_is_ready(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    response, _ = await create_session(client, root)
    session_id = response.json()["id"]
    from zeekagent.domain.resources import UserInput
    from zeekagent.domain.runs import TurnCreate

    accepted = await app.state.runs.create_turn(
        session_id,
        TurnCreate(
            input=UserInput.model_validate({"content_blocks": [{"type": "text", "text": "hello"}]})
        ),
        "turn",
    )
    assert accepted.status_code == 202
    assert await app.state.runs.claim("test-worker") is None
    await finish_copy(app)
    claimed = await app.state.runs.claim("test-worker")
    assert claimed is not None
    assert claimed.session_id == session_id


async def test_failed_copy_keeps_session_and_can_be_explicitly_resumed(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "file").write_text("large")
    app.state.settings.working_copies.max_file_bytes = 2
    response, _ = await create_session(client, root)
    copy_id = response.json()["working_copy_id"]
    dispatcher = JobDispatcher(
        app.state.jobs, {"working_copy": JobHandler(app.state.working_copies.execute)}
    )
    await dispatcher.start()
    try:
        for _ in range(300):
            copy = await app.state.working_copies.get(copy_id)
            if copy.status == "failed":
                break
            await asyncio.sleep(0.02)
        assert copy.status == "failed"
        assert copy.diagnostics[0].code == "capacity_exceeded"
        assert (await client.get(response.headers["Location"])).status_code == 200
        job = await app.state.jobs.get(copy.job_id)
        app.state.settings.working_copies.max_file_bytes = 100
        resumed = await app.state.jobs.resume(
            job.id, JobResume(expected_version=job.version), job.version, "retry"
        )
        assert resumed.status_code == 202
        dispatcher.notify()
        for _ in range(300):
            copy = await app.state.working_copies.get(copy_id)
            if copy.status == "ready":
                break
            await asyncio.sleep(0.02)
        assert copy.status == "ready"
        assert (await app.state.jobs.get(job.id)).attempts == 2
    finally:
        await dispatcher.stop()


async def test_restart_reuses_frozen_baseline_after_interrupted_materialization(tmp_path):
    settings = AppSettings(data_dir=tmp_path / "data")
    root = tmp_path / "project"
    root.mkdir()
    (root / "file").write_text("frozen")
    first = create_app(settings, start_executor=False)
    async with first.router.lifespan_context(first):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(first), base_url="http://127.0.0.1:8765"
        ) as http:
            response, _ = await create_session(http, root)
            copy_id = response.json()["working_copy_id"]
        lease = await first.state.jobs.claim_next({"working_copy"})
        assert lease is not None
        result = await first.state.working_copies.execute(lease)
        previous_root = result.root_path
        # Simulate process loss before the successful job transaction.
    (root / "file").write_text("later")
    restarted = create_app(settings, start_executor=False)
    async with restarted.router.lifespan_context(restarted):
        await restarted.state.jobs.recover_interrupted()
        await finish_copy(restarted)
        copy = await restarted.state.working_copies.get(copy_id)
        assert copy.root_path != previous_root
        assert (Path(copy.root_path) / "file").read_text() == "frozen"


async def test_projects_cannot_relax_user_exclusion_policy(app, client, tmp_path):
    root = tmp_path / "project"
    (root / ".zeek").mkdir(parents=True)
    (root / ".zeek/config.yaml").write_text("settings:\n  working_copies:\n    include: [.env]\n")
    response, _ = await create_session(client, root)
    from zeekagent.domain.errors import ServiceError

    with pytest.raises(ServiceError) as error:
        await finish_copy(app)
    assert error.value.status_code == 422
    assert response.json()["working_copy_id"] is not None


async def test_cancelled_thread_finishes_before_cancellation_is_returned():
    import threading

    started = threading.Event()
    completed = threading.Event()
    control = CaptureControl(10)

    def work():
        started.set()
        control.stop.wait(5)
        completed.set()

    task = asyncio.create_task(owned_thread(work, control))
    await asyncio.to_thread(started.wait, 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert completed.is_set()


async def test_workspace_less_session_has_no_copy_or_preparation_job(app, client):
    response = await client.post(
        "/api/v1/sessions",
        json={"execution_mode": "trusted_local", "workspace_id": None},
        headers={"Idempotency-Key": "chat"},
    )
    assert response.status_code == 201
    assert response.json()["working_copy_id"] is None
    assert await app.state.jobs.claim_next({"working_copy"}) is None


async def test_unarchiving_a_legacy_workspace_session_allocates_its_missing_copy(
    app, client, tmp_path
):
    from zeekagent.application.resources import ResourceService
    from zeekagent.domain.resources import SessionCreate, SessionPatch, WorkspaceCreate

    root = tmp_path / "legacy"
    root.mkdir()
    legacy = ResourceService(app.state.connections.business)
    workspace = await legacy.create_workspace(
        WorkspaceCreate(root_path=str(root)), "legacy-workspace"
    )
    created = await legacy.create_session(
        SessionCreate(workspace_id=str(workspace.body["id"]), execution_mode="trusted_local"),
        "legacy-session",
    )
    session = await legacy.update_session(str(created.body["id"]), SessionPatch(archived=True), 1)
    await app.state.working_copies.prepare_legacy_sessions()
    assert await app.state.jobs.claim_next({"working_copy"}) is None
    response = await client.patch(
        f"/api/v1/sessions/{session.id}",
        json={"archived": False},
        headers={"If-Match": f'"{session.version}"'},
    )
    assert response.status_code == 200, response.text
    assert response.json()["working_copy_id"] is not None
    assert (await app.state.jobs.claim_next({"working_copy"})) is not None


async def test_git_recovery_rejects_a_replaced_original_directory(app, client, tmp_path):
    import shutil

    from tests.persistence.test_workspace_capture import init_git, native
    from zeekagent.domain.errors import ServiceError

    root = tmp_path / "project"
    root.mkdir()
    init_git(root)
    (root / "file").write_text("baseline")
    native(root, "add", ".")
    native(root, "commit", "-m", "baseline")
    await create_session(client, root)
    lease = await app.state.jobs.claim_next({"working_copy"})
    assert lease is not None
    await app.state.working_copies.execute(lease)
    failed = await app.state.jobs.finish(lease, "failed")
    moved = tmp_path / "previous"
    root.rename(moved)
    shutil.copytree(moved, root)
    await app.state.jobs.resume(
        failed.id, JobResume(expected_version=failed.version), failed.version, "retry-source"
    )
    retry = await app.state.jobs.claim_next({"working_copy"})
    assert retry is not None
    with pytest.raises(ServiceError) as failure:
        await app.state.working_copies.execute(retry)
    assert failure.value.status_code == 409
