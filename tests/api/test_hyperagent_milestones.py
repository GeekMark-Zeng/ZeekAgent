"""Conversation updates from actual work, without coordination calls or a delivery verdict."""

import asyncio

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_dispatch import (
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_notifications import page
from tests.api.test_hyperagent_receiver_instructions import dispatched
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.domain.runs import PhaseSummary


async def test_managed_verification_publishes_distinct_facts_before_delivery(tmp_path):
    directory = tmp_path / "project"
    proposal = {"workspace_reference": str(directory), "outcome": "Inspect the project."}
    async with dispatch_service(tmp_path, [proposal], hold_execution=True) as (
        app,
        client,
        release,
        started,
        calls,
    ):
        await register(client, directory)
        goal = await accepted(
            client, await allow_dispatch(client), f'Inspect "{directory}".', "milestones"
        )
        await asyncio.wait_for(started.wait(), 10)
        (task,) = await dispatched(client, goal, 1)
        count = len(calls)
        journal = ExecutionJournal(app.state.connections.business)
        filters = {"objective_id": goal, "include_execution_summaries": True}
        paths = ["private.py", "README.md", "private.py"]

        async def started_phase(name, reports, *, iteration=0, recovery=0):
            details = dict(
                changed_paths=paths,
                reports=reports,
                required_checks=["acceptance"],
                recovery_round=recovery,
            )
            await journal.phase(
                task["run_id"],
                1,
                PhaseSummary(phase=name, status="started", iteration=iteration, details=details),
            )

        try:
            await started_phase("verify", {})
            initial = (await page(client, **filters))["items"]
            assert [row["purpose"] for row in initial if row["purpose"] == "milestone"] == [
                "milestone"
            ]
            blocked = {
                "required": True,
                "stale": False,
                "report": {
                    "status": "blocked",
                    "acceptance_items": [{"status": "passed"}, {"status": "blocked"}],
                },
            }
            await started_phase("verify", {"acceptance": blocked}, recovery=1)
            await started_phase("verify", {"acceptance": blocked}, recovery=2)
            failure = {
                "required": True,
                "stale": False,
                "report": {"status": "failed", "findings": ["private detail", "second gap"]},
            }
            await started_phase("fix", {"acceptance": {**failure, "stale": True}}, iteration=1)
            reports = {"acceptance": failure, "historical:old": failure, "optional": failure}
            await started_phase("fix", reports, iteration=2)
            await started_phase("fix", reports, iteration=3)
            updates = (await page(client, **filters))["items"]
            assert not any(
                row["purpose"] in {"execution_summary", "workspace_report", "final"}
                for row in updates
            )
            notices = [row for row in updates if row["purpose"] == "milestone"]
            assert [
                (row["source"]["milestone"], row["source"]["count"]) for row in reversed(notices)
            ] == [("checking", 2), ("rechecking", 1), ("repairing", 2)]
            for notice in notices:
                assert_design_schema("HyperNotification", notice)
                assert notice["source"]["session_id"] == task["session_id"]
                assert notice["state"] == "recorded" and "private" not in str(notice)
            assert not any(
                row["purpose"] == "milestone"
                for row in (await page(client, objective_id=goal))["items"]
            )
            assert len(calls) == count
        finally:
            release.set()
        await wait_status(
            client, task["run_id"], "succeeded", database=app.state.connections.business
        )
