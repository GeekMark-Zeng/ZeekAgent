"""A failed copy can be repaired without holding another managed workspace's last place."""

import asyncio

from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_notifications import page, read
from tests.api.test_hyperagent_receiver_instructions import dispatched
from zeekagent.domain.jobs import JobResume


async def test_failed_copy_releases_the_seat_and_repair_reuses_the_original_queued_run(
    tmp_path, monkeypatch
):
    bad, good = [tmp_path / name / "project" for name in ("billing", "shipping")]
    proposals = [{"outcome": "Review billing", "workspace_reference": str(bad)}]
    async with dispatch_service(tmp_path, proposals, hold_execution=True) as (
        app,
        client,
        release,
        *_,
    ):
        await register(client, bad)
        await register(client, good)
        app.state.settings.working_copies.max_file_bytes = 2
        (bad / "report.txt").write_text("oversized fixture", encoding="utf-8")
        epoch = await allow_dispatch(client, window=1)
        prepared, publish = asyncio.Event(), asyncio.Event()
        finish = app.state.jobs.finish

        async def hold_copy_result(lease, status, **kwargs):
            if lease.job.kind == "working_copy" and not publish.is_set():
                prepared.set()
                await publish.wait()
            return await finish(lease, status, **kwargs)

        monkeypatch.setattr(app.state.jobs, "finish", hold_copy_result)
        try:
            goal = await accepted(client, epoch, f'Review "{bad}".', "blocked")
            (item,) = await dispatched(client, goal, 1)
            await asyncio.wait_for(prepared.wait(), 8)
            detail = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
            assert (
                detail["activity"] == "preparing_workspace" and detail["run_id"] == item["run_id"]
            )
        finally:
            publish.set()
        session = (await client.get("/api/v1/sessions/" + item["session_id"])).json()

        async def copy_status(expected):
            async with asyncio.timeout(8):
                while True:
                    wake = app.state.connections.business.events_committed
                    copy = await app.state.working_copies.get(session["working_copy_id"])
                    if copy.status == expected:
                        return copy
                    await wake.wait()

        failed = await copy_status("failed")
        assert failed.diagnostics[0].code == "capacity_exceeded"
        blocked = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        assert blocked["activity"] == "dispatch_blocked"
        (notice,) = (await page(client, objective_id=goal))["items"]
        assert notice["purpose"] == "blocked" and notice["state"] == "pending"
        assert (await page(client, objective_id=goal, pending_only=True))["items"] == [notice]
        assert notice["source"]["session_id"] == item["session_id"]
        assert notice["source"]["label"] == failed.diagnostics[0].message
        assert (await read(client, notice, epoch, "seen-blocker")).status_code == 200
        proposals[:] = [{"outcome": "Review shipping", "workspace_reference": str(good)}]
        second = await accepted(client, epoch, f'Review "{good}".', "healthy")
        (sibling,) = await dispatched(client, second, 1)
        await wait_status(client, sibling["run_id"], "running")
        app.state.settings.working_copies.max_file_bytes = 100
        job = await app.state.jobs.get(failed.job_id)
        resumed = await app.state.jobs.resume(
            job.id, JobResume(expected_version=job.version), job.version, "retry-copy"
        )
        assert resumed.status_code == 202
        await copy_status("ready")
        assert (await client.get("/api/v1/runs/" + item["run_id"])).json()["status"] == "queued"
        assert (await client.get(f"{ROOT}/tasks/{item['id']}")).json()[
            "activity"
        ] == "waiting_capacity"
        waiting = await client.get(
            ROOT + "/tasks", params={"objective_id": goal, "activity": "waiting_capacity"}
        )
        assert [row["id"] for row in waiting.json()["items"]] == [item["id"]]
        (history,) = (await page(client, objective_id=goal))["items"]
        assert (await page(client, objective_id=goal, pending_only=True))["items"] == []
        assert (
            history["id"] == notice["id"]
            and history["state"] == "resolved"
            and history["source"] is None
        )
        release.set()
        await wait_status(client, sibling["run_id"], "succeeded")
        original = await wait_status(client, item["run_id"], "succeeded")
        assert original["generation"] == 1
