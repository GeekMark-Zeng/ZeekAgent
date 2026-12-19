"""Execute compatible local tests for two deliberately incompatible workspace deliverables."""

import asyncio
import json
import sys

import pytest
from sqlalchemy import select, update

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, wait_plan
from tests.api.test_resource_lifecycle import remove
from tests.api.test_session_starts import wait_job
from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import mandates


@pytest.mark.skipif(sys.platform != "win32", reason="Native read-only validation requires Windows")
async def test_two_verified_local_deliveries_do_not_supply_joint_acceptance(tmp_path):
    api, web = tmp_path / "server" / "api", tmp_path / "client" / "web"
    requests = [
        f'Run the local API check in "{api}".',
        f'Run the local page check in "{web}".',
        "Save a record through the service and reopen it from the page.",
    ]
    plans = [
        {"outcome": "Check the API implementation", "workspace_reference": str(api)},
        {"outcome": "Check the page implementation", "workspace_reference": str(web)},
    ]
    owners = [
        dict(input_revision=1, quote=text, owner_index=owner, participant_indices=participants)
        for text, owner, participants in zip(requests, [0, 1, 1], [[0], [1], [0, 1]], strict=True)
    ]
    counts = [0, 0]
    processes = {}

    async def reply(body):
        delegated = json.dumps(body["messages"])
        index = int("Check the page implementation" in delegated)
        counts[index] += 1
        if counts[index] == 1:
            return tool_stream(
                [("write_file", {"path": "verification.md", "content": requests[index]})]
            )
        if counts[index] == 2:
            return tool_stream(
                [
                    (
                        "run_validation",
                        {
                            "program": "node",
                            "argv": ["--test", "local.test.cjs"],
                            "input_paths": ["."],
                        },
                    )
                ]
            )
        if counts[index] == 3:
            result = json.loads(
                next(m["content"] for m in reversed(body["messages"]) if m["role"] == "tool")
            )
            assert result["exit_code"] == 0, result
            processes[index] = result["process_id"]
            receipt = submission(
                paths=["verification.md", "ledger.cjs", "local.test.cjs"],
                process_ids=[processes[index]],
            )
            item = receipt["report"]["acceptance_items"][0]
            item.update(
                requirement=requests[index],
                evidence="The native Node test passed at the local entry point.",
            )
            if index == 1:
                # Even an explicit claim for the joint criterion with a successful page-side
                # process cannot attest interaction with the other workspace's real service.
                receipt["report"]["acceptance_items"].append(
                    {
                        **item,
                        "requirement": requests[2],
                        "evidence": "The page saved and reopened a record using its stub.",
                    }
                )
            return tool_stream([("submit_verification", receipt)])
        return chat_stream()

    async with dispatch_service(tmp_path, plans, source_assignments=owners, main_reply=reply) as (
        app,
        client,
        *_,
    ):
        await register(client, api, "API")
        await register(client, web, "Web")
        (api / "ledger.cjs").write_text(
            "const records = new Map();\n"
            "exports.save = (value) => { records.set(7, value); return {record_id: 7}; };\n"
            "exports.reopen = (id) => records.get(id);\n",
            encoding="utf-8",
        )
        (web / "ledger.cjs").write_text(
            "exports.saveAndReopen = (api, value) => api.reopen(api.save(value).id);\n",
            encoding="utf-8",
        )
        header = 'const test = require("node:test"), assert = require("node:assert/strict");\n'
        (api / "local.test.cjs").write_text(
            header + 'test("save then reopen", () => { const a = require("./ledger.cjs"); '
            'assert.equal(a.reopen(a.save("dock").record_id), "dock"); });',
            encoding="utf-8",
        )
        (web / "local.test.cjs").write_text(
            header
            + 'test("page reopens the saved record", () => { const page = require("./ledger.cjs"); '
            'const api = {save: () => ({id: 7}), reopen: id => id === 7 ? "dock" : undefined}; '
            'assert.equal(page.saveAndReopen(api, "dock"), "dock"); });',
            encoding="utf-8",
        )
        epoch = await allow_dispatch(client)
        accepted = await client.post(
            ROOT + "/objectives",
            headers=key("local-checks"),
            json={
                "database_epoch": epoch,
                "text": "\n".join(requests),
                "execution_settings": {"permission_level": "workspace_full"},
            },
        )
        assert accepted.status_code == 202, accepted.text
        goal = accepted.json()["objective_id"]
        async with asyncio.timeout(30):
            while True:
                changed = app.state.connections.business.events_committed
                work = (await client.get(ROOT + "/tasks", params={"objective_id": goal})).json()[
                    "items"
                ]
                if len(work) == 2 and all(row["activity"] == "execution_finished" for row in work):
                    break
                await changed.wait()
        for work_item in work:
            execution = (await client.get(f"{ROOT}/tasks/{work_item['id']}")).json()["execution"]
            assert execution["delivery"]["verification_status"] == "completed", execution
        rows = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert [row["state"] for row in rows] == [
            "local_verified",
            "local_verified",
            "joint_evidence_required",
        ]
        for index, row in enumerate(rows[:2]):
            assert row["evidence"]["process_ids"] == [processes[index]]
            assert row["evidence"]["snapshot_id"] and row["evidence"]["message_id"]
        assert rows[2].get("evidence") is None
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"
        first = (await client.get(f"{ROOT}/tasks/{rows[0]['owner_task_id']}")).json()
        deleted = await remove(client, first["session_id"])
        assert (await wait_job(client, deleted.json()["job_id"]))["status"] == "succeeded"
        updated = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert updated[0]["state"] == "evidence_stale" and not updated[0].get("evidence")
        assert updated[1]["evidence"] == rows[1]["evidence"]
        async with app.state.connections.engine.connect() as connection:
            retained = await connection.scalar(
                select(file_snapshots.c.id).where(
                    file_snapshots.c.id == rows[0]["evidence"]["snapshot_id"]
                )
            )
            assert retained is None


async def test_revoking_an_earlier_input_invalidates_evidence_from_a_later_assignment(tmp_path):
    workspace = tmp_path / "guide"
    outcome = "Document the return window."
    proposals = [{"outcome": outcome, "workspace_reference": None}]
    owners = [dict(input_revision=1, quote=outcome, owner_index=0, participant_indices=[0])]
    receipt = submission()
    receipt["report"]["acceptance_items"][0].update(requirement=outcome, evidence_kind="inspection")
    replies = iter(
        [
            tool_stream(
                [
                    (
                        "write_file",
                        {"path": "guide.md", "content": "Returns are accepted for 30 days."},
                    )
                ]
            ),
            tool_stream([("read_file", {"path": "guide.md"})]),
            tool_stream([("submit_verification", receipt)]),
            chat_stream(),
        ]
    )

    async def reply(_):
        return next(replies)

    async with dispatch_service(
        tmp_path, proposals, source_assignments=owners, main_reply=reply
    ) as (
        app,
        client,
        *_,
    ):
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, outcome, "request-guide")
        assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 0
        await register(client, workspace)
        proposals[0]["workspace_reference"] = str(workspace)
        path = f"{ROOT}/objectives/{goal}"
        followup = await client.post(
            path + "/inputs",
            headers=key("choose-guide"),
            json={
                "database_epoch": epoch,
                "text": f'Use the guide in "{workspace}".',
                "execution_settings": {"permission_level": "workspace_full"},
            },
        )
        assert followup.status_code == 202, followup.text
        work = await wait_task(app, client, goal, "dispatched")
        task = (await client.get(f"{ROOT}/tasks/{work['id']}")).json()
        await wait_status(client, task["run_id"], "succeeded")
        checklist = path + "/requirements"
        original, choice = (await client.get(checklist)).json()["items"]
        assert original["state"] == "local_verified" and original["evidence"]["process_ids"] == []
        assert original["source_input_id"] != task["source_input_id"]
        async with app.state.connections.business.transaction() as tx:
            result = await tx.connection.execute(
                update(mandates)
                .where(mandates.c.issuer_ref == original["source_input_id"])
                .values(status="revoked")
            )
            assert result.rowcount == 1
        updated, same_choice = (await client.get(checklist)).json()["items"]
        assert updated["state"] == "evidence_stale" and not updated.get("evidence")
        assert same_choice == choice
