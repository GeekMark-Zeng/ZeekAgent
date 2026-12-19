"""A terminal Run in a shared workspace can still own unfinished native work at restore."""

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import insert

from tests.api.test_hyperagent_dispatch import (
    dispatch_service,
    restrict_original_dispatch,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_hyperagent_restore_review import decision, queued_backup, restore
from zeekagent.adapters.storage.internal.persistence.agent_task_leases import TaskLeaseStore
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import work_items
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import utc_now
from zeekagent.service.bootstrap import create_app


@pytest.mark.parametrize("peer", ["expired_lease", "unsettled_process", "settled"])
async def test_restore_checks_other_managed_runs_in_the_same_workspace(tmp_path, monkeypatch, peer):
    project = tmp_path / "project"
    maintenance, backup, goal, idle, epoch = await queued_backup(tmp_path, project, monkeypatch)
    restrict_original_dispatch(monkeypatch, work_items.c.id != idle)
    proposal = {"outcome": "Inspect the local files", "workspace_reference": str(project)}
    async with dispatch_service(tmp_path, [proposal], hold_execution=True) as (
        app,
        client,
        resume,
        invoked,
        _,
    ):
        other = await accepted(client, epoch, f'Inspect files in "{project}".', "other-goal")
        item = await wait_task(app, client, other, "dispatched")
        await asyncio.wait_for(invoked.wait(), 8)
        task = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        run = (await client.get("/api/v1/runs/" + task["run_id"])).json()
        database = app.state.connections.business
        context = ExecutionContext(mode="trusted_local")
        if peer == "unsettled_process":
            op = await app.state.operations.register(
                "inspect",
                {"program": "inspect"},
                {},
                context,
                run_id=run["id"],
                generation=run["generation"],
            )
            effect = await app.state.operations.record_start(op.id, op.version)
            await app.state.operations.record_result(effect, "succeeded", {"started": True})
        resume.set()
        await wait_status(client, run["id"], "succeeded")
        # Model the durable records left between parent completion and child/process cleanup.
        if peer == "expired_lease":
            repository = AgentTaskRepository(database, task["development_id"])
            worker = await repository.create(
                "check",
                AgentTaskContract(
                    title="Check",
                    purpose="analysis",
                    task="Inspect local files.",
                    acceptance_criteria=["Record the result."],
                ),
                run["id"],
                run["generation"],
            )
            await repository.change(worker.id, worker.revision, status="cancelled")
            lease = await TaskLeaseStore(database, "prior-worker").acquire(
                worker.id, now=utc_now() - timedelta(hours=1)
            )
            assert lease is not None
        elif peer == "unsettled_process":
            now = utc_now()
            process = Process(
                id="unfinished-process",
                created_at=now,
                updated_at=now,
                run_id=run["id"],
                job_id=None,
                generation=run["generation"],
                operation_id=op.id,
                command_digest=op.action_digest,
                execution_context=context,
                status="recovery_required",
            )
            async with database.transaction() as tx:
                await tx.connection.execute(
                    insert(processes).values(
                        id=process.id,
                        created_at=now.isoformat(),
                        updated_at=now.isoformat(),
                        run_id=run["id"],
                        operation_id=op.id,
                        status=process.status,
                        snapshot_json=process.model_dump(mode="json"),
                    )
                )

    await restore(maintenance, backup)
    app = create_app(maintenance.settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        path = f"{ROOT}/objectives/{goal}"
        review = (await client.get(path + "/restore-review")).json()
        (entry,) = review["items"]
        assert entry["task_id"] == idle
        if peer == "settled":
            assert entry["reason"] == "new_instruction_allowed" and entry["permission_ceiling"]
        else:
            assert entry["reason"] == review["eligibility"] == "unknown_effects"
            assert not entry.get("permission_ceiling")
            headers = {**key("unknown-peer"), "If-Match": (await client.get(path)).headers["etag"]}
            refused = await client.post(
                path + "/resume", headers=headers, json=decision(review, "Inspect again.")
            )
            assert (
                refused.status_code == 409
                and refused.json()["error"]["details"]["reason"] == "unknown_effects"
            )
