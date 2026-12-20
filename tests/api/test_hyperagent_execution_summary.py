"""Delivery reporting and coordination completion have independent evidence."""

import asyncio
import json

import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_dispatch import (
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_notifications import page
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_workspace_policy import change, policy_url
from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name


async def test_normal_execution_summary_is_available_before_formal_acceptance(tmp_path):
    directory = tmp_path / "journal"
    duty = f'In "{directory.as_posix()}" inspect release.txt.'
    release = asyncio.Event()

    async def respond(body):
        if schema_name(body) == "VerificationReport":
            report = submission(paths=["release.txt"])["report"]
            report.update(
                status="blocked", summary="The signed reference is absent.", user_answer=None
            )
            report["acceptance_items"][0].update(
                requirement=duty, status="blocked", evidence="The signed reference is absent."
            )
            return json_stream(report)
        await release.wait()
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": duty, "workspace_reference": str(directory)}],
        source_assignments=[
            dict(input_revision=1, quote=duty, owner_index=0, participant_indices=[0])
        ],
        main_reply=respond,
        verification_requested=True,
    ) as (app, client, _, _, model_calls):
        await register(client, directory, "journal")
        (directory / "release.txt").write_text("Unsigned report.", encoding="utf-8")
        goal = await accepted(client, await allow_dispatch(client), duty, "inspect-only")
        filters = {"objective_id": goal, "include_execution_summaries": True}
        try:
            (item,) = await dispatched(client, goal, 1)
            running = (await page(client, **filters))["items"]
            assert all(row["purpose"] != "execution_summary" for row in running)
        finally:
            release.set()
        await wait_status(
            client, item["run_id"], "succeeded", database=app.state.connections.business
        )
        detail = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        assert detail["closure"] == "open" and not detail.get("completion")
        call_count = len(model_calls)
        received = (await page(client, **filters))["items"]
        (notice,) = [row for row in received if row["purpose"] == "execution_summary"]
        assert_design_schema("HyperNotification", notice)
        assert notice["state"] == "recorded"
        (result,) = notice["execution_summary"]
        assert result == {
            "task_id": item["id"],
            "workspace_id": item["workspace_id"],
            "workspace_name": "journal",
            "session_id": item["session_id"],
            "status": "completed",
            "verification_status": "incomplete",
            "verification_issue": "blocked",
        }
        assert (await page(client, **filters))["items"] == received
        ordinary = (await page(client, objective_id=goal))["items"]
        assert all(row["purpose"] != "execution_summary" for row in ordinary)
        assert len(model_calls) == call_count
        path = f"/api/v1/workspaces/{item['workspace_id']}"
        current = await client.get(path)
        archived = await client.patch(
            path, headers={"If-Match": current.headers["etag"]}, json={"archived": True}
        )
        assert archived.status_code == 200
        (historic,) = [
            row
            for row in (await page(client, **filters))["items"]
            if row["purpose"] == "execution_summary"
        ]
        assert historic["id"] == notice["id"]
        assert historic["execution_summary"][0]["session_id"] is None
        assert historic["execution_summary"][0]["verification_status"] == "incomplete"
        assert "verification_issue" not in historic["execution_summary"][0]


async def test_execution_summary_distinguishes_failure_and_stopping_before_dispatch(tmp_path):
    labels = ("ready", "audit", "paused")
    directories = [tmp_path / label / "project" for label in labels]
    duties = [
        f'In "{directory.as_posix()}" inspect the {label.upper()}_ONLY file.'
        for label, directory in zip(labels, directories, strict=True)
    ]

    async def respond(body):
        if "AUDIT_ONLY" in json.dumps(body["messages"]):
            return httpx2.Response(
                400, json={"error": {"message": "This workspace model call failed."}}
            )
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [
            {"outcome": duty, "workspace_reference": str(directory)}
            for duty, directory in zip(duties, directories, strict=True)
        ],
        source_assignments=[
            dict(input_revision=1, quote=duty, owner_index=index, participant_indices=[index])
            for index, duty in enumerate(duties)
        ],
        main_reply=respond,
    ) as (app, client, _, _, _):
        registered = [
            await register(client, directory, label)
            for directory, label in zip(directories, labels, strict=True)
        ]
        paused = registered[-1]["id"]
        policy = await client.get(policy_url(paused))
        assert (await change(client, paused, policy, "paused", "pause-intake")).status_code == 200
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join(duties), "mixed-execution")
        filters = {"objective_id": goal, "include_execution_summaries": True}
        queued = await wait_task(app, client, goal, "workspace_dispatch_paused")
        stopped_path = f"{ROOT}/tasks/{queued['id']}"
        assert not (await client.get(stopped_path)).json().get("run_id")
        listing = await client.get(f"{ROOT}/tasks", params={"objective_id": goal})
        for workspace, expected in zip(registered[:2], ("succeeded", "failed"), strict=True):
            task = next(
                row for row in listing.json()["items"] if row["workspace_id"] == workspace["id"]
            )
            route = f"{ROOT}/tasks/{task['id']}"
            async with asyncio.timeout(8):
                while True:
                    changed = app.state.connections.business.events_committed
                    run_id = (await client.get(route)).json().get("run_id")
                    if run_id:
                        break
                    await changed.wait()
            await wait_status(client, run_id, expected, database=app.state.connections.business)
        before = (await page(client, **filters))["items"]
        assert all(row["purpose"] != "execution_summary" for row in before)
        resource = await client.get(stopped_path)
        stop = await client.post(
            stopped_path + "/stop",
            headers={**key("stop-queued"), "If-Match": resource.headers["etag"]},
            json={"database_epoch": epoch, "objective_id": goal},
        )
        assert stop.status_code == 202, stop.text
        (notice,) = [
            row
            for row in (await page(client, **filters))["items"]
            if row["purpose"] == "execution_summary"
        ]
        assert [(row["workspace_name"], row["status"]) for row in notice["execution_summary"]] == [
            ("ready", "completed"),
            ("audit", "failed"),
            ("paused", "incomplete"),
        ]
        assert notice["execution_summary"][-1]["session_id"] is None
        detail = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        assert detail["closure"] == "open" and not detail.get("completion")


@pytest.mark.parametrize(
    "required,issue",
    [
        (["passed"], None),
        (["missing"], "blocked"),
        (["blocked", "stale"], "stale"),
        (["failed", "stale"], "failed"),
    ],
)
def test_summary_prioritizes_current_required_failures_and_ignores_optional_checks(required, issue):
    from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_summary import (
        verification_issue,
    )
    from zeekagent.domain.hyper_tasks import HyperCheckSummary

    checks = [
        HyperCheckSummary(name=str(index), status=state, required=True)
        for index, state in enumerate(required)
    ]
    checks.append(HyperCheckSummary(name="optional", status="failed", required=False))
    assert verification_issue(checks) == issue


async def test_workspace_check_projection_rejects_a_run_from_another_workspace(tmp_path):
    from tests.api.test_hyperagent_delivery_summary import deliveries
    from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import (
        verification_checks,
    )

    async with deliveries(tmp_path) as (app, client, _, _, work, *_):
        owner, other = work
        database = app.state.connections.business
        for task in work:
            await wait_status(client, task["run_id"], "succeeded", database=database)
        async with database.engine.connect() as connection:
            snapshot, checks = await verification_checks(
                connection, owner["run_id"], owner["workspace_id"]
            )
            assert snapshot and checks
            assert await verification_checks(
                connection, owner["run_id"], other["workspace_id"]
            ) == (
                None,
                [],
            )
