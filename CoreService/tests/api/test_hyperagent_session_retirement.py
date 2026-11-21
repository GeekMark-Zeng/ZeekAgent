"""Retiring a project session must preserve the global responsibilities and sibling work."""

import asyncio
from copy import deepcopy

import pytest
from sqlalchemy import delete, select, text, update

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_resource_lifecycle import remove
from tests.api.test_session_starts import wait_job
from zeekagent.modules.service.internal.application import session_cleanup_batches
from zeekagent.modules.storage.api.job_tables import jobs as job_table
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import plan_outcomes


@pytest.mark.parametrize(
    "old_journal", ["", "prepared", "partially_applied"], ids=["new", "resumed-v2", "partial-v2"]
)
async def test_retiring_one_managed_session_keeps_the_goal_and_sibling_delivery(
    tmp_path, monkeypatch, old_journal
):
    first, second = tmp_path / "one" / "west", tmp_path / "two" / "east"
    jobs = [
        {"outcome": "Review " + folder.name, "workspace_reference": str(folder)}
        for folder in (first, second)
    ]
    async with dispatch_service(tmp_path, jobs) as (app, client, *_):
        for folder in (first, second):
            await register(client, folder)
        epoch = await allow_dispatch(client)
        source_text = f'Review "{first}" and "{second}".'
        goal = await accepted(client, epoch, source_text, "both")
        async with asyncio.timeout(10):
            while True:
                changed = app.state.connections.business.events_committed
                items = await task_rows(client, goal)
                if len(items) == 2 and all(row["state"] == "dispatched" for row in items):
                    break
                await changed.wait()
        paths = [f"{ROOT}/tasks/{row['id']}" for row in items]
        old, peer = [(await client.get(path)).json() for path in paths]
        for task in (old, peer):
            await wait_status(client, task["run_id"], "succeeded")
        peer = (await client.get(paths[1])).json()
        inputs = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
        if old_journal:
            original = session_cleanup_batches.reclaim_private

            async def interrupt_after_old_inventory(service, job_id, inventory):
                legacy = deepcopy(inventory)
                legacy["version"] = 2
                legacy["tables"].insert(
                    0,
                    {
                        "name": "zeek_hyper_plan_outcomes",
                        "scope": {"objective_id": [goal], "input_revision": [1]},
                    },
                )
                legacy["owners"].append(goal)
                async with service.database.transaction() as tx:
                    if old_journal == "partially_applied":
                        legacy["progress"].update(phase="tables", table=1)
                        await tx.connection.execute(
                            delete(plan_outcomes).where(
                                plan_outcomes.c.objective_id == goal,
                                plan_outcomes.c.requirement_id == old["requirement_id"],
                            )
                        )
                    payload = await tx.connection.scalar(
                        select(job_table.c.payload_json).where(job_table.c.id == job_id)
                    )
                    await tx.connection.execute(
                        update(job_table)
                        .where(job_table.c.id == job_id)
                        .values(payload_json={**payload, "cleanup_inventory": legacy})
                    )
                raise OSError("Interrupted after a version 2 inventory was saved")

            monkeypatch.setattr(
                session_cleanup_batches, "reclaim_private", interrupt_after_old_inventory
            )
        deleted = await remove(client, old["session_id"])
        cleanup = await wait_job(client, deleted.json()["job_id"], states=("failed", "succeeded"))
        if old_journal:
            assert cleanup["status"] == "failed"
            monkeypatch.setattr(session_cleanup_batches, "reclaim_private", original)
            resumed = await client.post(
                "/api/v1/jobs/" + cleanup["id"] + "/resume",
                json={"expected_version": cleanup["version"]},
                headers={
                    "If-Match": f'"{cleanup["version"]}"',
                    "Idempotency-Key": "resume-deletion",
                },
            )
            assert resumed.status_code == 202, resumed.text
            cleanup = await wait_job(client, cleanup["id"])
        assert cleanup["status"] == "succeeded", cleanup.get("error")
        source = await client.get(paths[0])
        assert source.status_code == 200 and source.json()["activity"] == "session_unavailable"
        assert source.json()["run_id"] is None and source.json()["execution"] is None
        assert (await client.get(f"/api/v1/runs/{old['run_id']}")).status_code == 404
        remaining = (await client.get(paths[1])).json()
        assert remaining["state"] == (
            "review_required" if old_journal == "partially_applied" else peer["state"]
        )
        assert (remaining["run_id"], remaining["execution"]["delivery"]) == (
            peer["run_id"],
            peer["execution"]["delivery"],
        )
        assert (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"] == inputs
        summary = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        assert summary["work_item_count"] == 2
        assert summary["review_required"] == (old_journal == "partially_applied")
        assert await accepted(client, epoch, source_text, "both") == goal
        async with app.state.connections.business.engine.connect() as connection:
            assert not (await connection.execute(text("PRAGMA foreign_key_check"))).all()


async def test_workspace_deletion_retains_the_responsibility_and_the_original_files(tmp_path):
    folder = tmp_path / "stock"
    async with dispatch_service(
        tmp_path, [{"outcome": "Describe stock", "workspace_reference": str(folder)}]
    ) as (app, client, *_):
        workspace = await register(client, folder)
        original = folder / "ledger.txt"
        original.write_text("Inventory", encoding="utf-8")
        goal = await accepted(
            client, await allow_dispatch(client), f'Describe "{folder}".', "stock"
        )
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        task = (await client.get(path)).json()
        await wait_status(client, task["run_id"], "succeeded")
        workspace_path = "/api/v1/workspaces/" + workspace["id"]
        version = (await client.get(workspace_path)).headers["etag"]
        deleted = await client.delete(
            workspace_path, headers={"If-Match": version, "Idempotency-Key": "remove-workspace"}
        )
        assert deleted.status_code == 204, deleted.text
        held = (await client.get(path)).json()
        assert (
            held["activity"],
            held["session_id"],
            held["development_id"],
            held["execution"],
        ) == (
            "workspace_unavailable",
            None,
            None,
            None,
        )
        assert held["requirement_id"] == task["requirement_id"]
        assert original.read_text(encoding="utf-8") == "Inventory"
