"""A pending workspace run becomes dispatchable when its copy commits."""

import asyncio
from contextlib import asynccontextmanager

import pytest

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_git_operations import request_git
from tests.api.test_working_copies import create_session, finish_copy
from tests.persistence.test_workspace_capture import init_git, native
from tests.runtime.test_configuration_continuation import verify_configuration_continuation
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.runs import TurnCreate


@asynccontextmanager
async def occupied_writer(app):
    acquired, release = asyncio.Event(), asyncio.Event()

    async def hold_writer():
        async with app.state.connections.business.transaction():
            acquired.set()
            await release.wait()

    writer = asyncio.create_task(hold_writer())
    try:
        await acquired.wait()
        yield
    finally:
        release.set()
        await writer


@pytest.mark.parametrize("queue", ["runs", "jobs"])
async def test_empty_dispatch_probe_finishes_while_another_writer_is_busy(app, queue):
    async with occupied_writer(app), asyncio.timeout(2):
        if queue == "runs":
            assert await app.state.runs.claim("idle-worker") is None
        else:
            assert await app.state.jobs.claim_next({"model_discovery", "session_title"}) is None


async def test_committed_agent_configuration_remains_readable_during_a_write(app, client):
    catalog = (await client.get("/api/v1/agents")).json()["items"]
    agent = next(item for item in catalog if item["source"]["scope"] == "builtin")
    async with occupied_writer(app), asyncio.timeout(2):
        current = await app.state.agents.catalog.row(agent["id"])
    assert current["snapshot_json"] == agent


@pytest.mark.parametrize("waiting_for", ["copy", "reservation"])
async def test_queued_but_ineligible_run_leaves_the_writer_free(app, client, tmp_path, waiting_for):
    project = tmp_path / "workspace"
    project.mkdir()
    created, _ = await create_session(client, project)
    session = created.json()
    if waiting_for == "reservation":
        await finish_copy(app)
        copy = await app.state.working_copies.get(session["working_copy_id"])
        reserved = await client.post(
            f"/api/v1/working-copies/{copy.id}/changesets",
            json={},
            headers={"If-Match": f'"{copy.version}"', "Idempotency-Key": "reserve-copy"},
        )
        assert reserved.status_code == 202, reserved.text
    turn = await app.state.runs.create_turn(
        session["id"],
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Wait"}]}),
        "waiting",
    )
    async with occupied_writer(app), asyncio.timeout(2):
        assert await app.state.runs.claim("idle-worker") is None
    assert (await app.state.runs.get(turn.body["run_id"])).status == "queued"


async def test_ready_copy_wakes_a_parked_worker_before_its_next_periodic_scan(
    tmp_path, monkeypatch
):
    staged, publish, notified = asyncio.Event(), asyncio.Event(), asyncio.Event()
    timestamps = {}
    clock = asyncio.get_running_loop().time

    def order_publication(app):
        jobs, runs, wake = app.state.jobs, app.state.runs, app.state.dispatcher.wake
        admit, finish, wait, claim = runs.create_turn, jobs.finish, wake.wait, runs.claim

        async def admit_turn(*args, **kwargs):
            turn = await admit(*args, **kwargs)
            timestamps.setdefault("accepted", clock())
            return turn

        async def finish_job(lease, status, **kwargs):
            ready = lease.job.kind == "working_copy" and status == "succeeded"
            if ready:
                staged.set()
                await publish.wait()
            job = await finish(lease, status, **kwargs)
            if ready:
                timestamps["committed"] = clock()
            return job

        async def wait_for_work():
            if (
                staged.is_set()
                and "accepted" in timestamps
                and not publish.is_set()
                and not wake.is_set()
            ):
                # Release the real transaction only after a scan found no runnable work.
                timestamps["parked"] = clock()
                publish.set()
                result = await wait()
                timestamps["woken"] = clock()
                notified.set()
                return result
            return await wait()

        async def claim_run(*args, **kwargs):
            started = clock()
            if "committed" in timestamps:
                timestamps.setdefault("first_scan_after_commit", started)
            run = await claim(*args, **kwargs)
            if run is not None and "claimed" not in timestamps:
                timestamps.update(scan=started, claimed=clock())
            return run

        monkeypatch.setattr(runs, "create_turn", admit_turn)
        monkeypatch.setattr(jobs, "finish", finish_job)
        monkeypatch.setattr(wake, "wait", wait_for_work)
        monkeypatch.setattr(runs, "claim", claim_run)

    try:
        await verify_configuration_continuation(
            tmp_path, True, configure_first_service=order_publication
        )
        assert notified.is_set(), "The run was picked up only after the periodic scan"
    except (TimeoutError, AssertionError) as exc:
        if "accepted" in timestamps:
            elapsed = {
                key: round((t - timestamps["accepted"]) * 1000) for key, t in timestamps.items()
            }
            exc.add_note(f"First run handoff in milliseconds after turn acceptance: {elapsed}")
        raise
    finally:
        publish.set()


async def test_rolled_back_copy_readiness_does_not_signal_runnable_work(
    app, client, tmp_path, monkeypatch
):
    project = tmp_path / "project"
    project.mkdir()
    response, _ = await create_session(client, project)
    copy_id = response.json()["working_copy_id"]
    jobs = app.state.jobs
    lease = await jobs.claim_next({"working_copy"})
    assert lease is not None
    result = await app.state.working_copies.execute(lease)
    append = Transaction.append_event

    async def fail_publication(transaction, draft):
        if draft.type == "job.status" and draft.payload.get("status") == "succeeded":
            raise RuntimeError("Cannot publish the completed copy")
        return await append(transaction, draft)

    with monkeypatch.context() as patch:
        patch.setattr(Transaction, "append_event", fail_publication)
        with pytest.raises(RuntimeError, match="Cannot publish the completed copy"):
            await jobs.finish(lease, "succeeded", result=result)

    assert (await app.state.working_copies.get(copy_id)).status == "preparing"
    assert not jobs.database.run_queue_changed.is_set()
    await jobs.finish(lease, "succeeded", result=result)
    assert (await app.state.working_copies.get(copy_id)).status == "ready"
    assert jobs.database.run_queue_changed.is_set()


@pytest.mark.parametrize("reservation", ["changeset", "git"])
async def test_releasing_a_workspace_reservation_notifies_a_waiting_run(
    app, client, tmp_path, reservation
):
    project = tmp_path / "project"
    project.mkdir()
    if reservation == "git":
        init_git(project)
    created, _ = await create_session(client, project)
    session = created.json()
    await finish_copy(app)
    if reservation == "git":
        branch = native(project, "symbolic-ref", "--short", "HEAD").decode().strip()
        reserved = await request_git(
            client, session["workspace_id"], "commit", head="unborn", branch=branch, message="Draft"
        )
    else:
        copy = await app.state.working_copies.get(session["working_copy_id"])
        reserved = await client.post(
            f"/api/v1/working-copies/{copy.id}/changesets",
            json={},
            headers={"If-Match": f'"{copy.version}"', "Idempotency-Key": "reserve"},
        )
    assert reserved.status_code == 202, reserved.text
    runs, jobs = app.state.runs, app.state.jobs
    message = {"content_blocks": [{"type": "text", "text": "Waiting"}]}
    turn = await runs.create_turn(
        session["id"], TurnCreate.model_validate({"input": message}), "turn"
    )
    assert await runs.claim("worker") is None
    wake = jobs.database.run_queue_changed
    wake.clear()
    async with jobs.database.transaction() as transaction:
        await jobs.request_cancel(transaction, reserved.json()["job_id"])
        assert not wake.is_set()
    assert wake.is_set(), "The reservation was released without notifying the run dispatcher"
    run = await runs.claim("worker")
    assert run is not None and run.id == turn.body["run_id"]
