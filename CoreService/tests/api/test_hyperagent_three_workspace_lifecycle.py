"""A stopped objective preserves the distinct outcomes of its three native workspaces."""

import asyncio
import json
import sqlite3
from collections import Counter
from contextlib import closing
from hashlib import sha256

import httpx2

from tests.api.test_hyperagent_dependencies import link, tasks
from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, wait_status
from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_task_controls import wait_activity
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app

NAMES = ("Catalog", "Packing", "Audit")
OUTCOMES = (
    "Prepare the outbound manifest",
    "Check the versioned manifest",
    "Inspect the independent note",
)
CLAUSES = (
    "Publish the dispatch manifest in Catalog desk.",
    "Check the delivered manifest in Packing desk.",
    "Review the release note independently in Audit desk.",
)
MANIFEST = "Dispatch 842\nCount: 17\n"
AUDIT_NOTE = "Initial inspection recorded.\n"


class WorkspaceReplies:
    def __init__(self):
        self.steps = Counter()
        self.producer_ready = asyncio.Event()
        self.publish = asyncio.Event()
        self.audit_ready = asyncio.Event()
        self.consumer_written = asyncio.Event()
        self.finish_audit = asyncio.Event()
        self.received = None

    async def __call__(self, body):
        messages = body["messages"]
        text = json.dumps(messages)
        (owner,) = [name for name, title in zip(NAMES, OUTCOMES, strict=True) if title in text]
        self.steps[owner] += 1
        step = self.steps[owner]
        if owner == "Catalog":
            if step == 1:
                self.producer_ready.set()
                await self.publish.wait()
                return tool_stream([("write_file", {"path": "manifest.md", "content": MANIFEST})])
            if step == 2:
                return tool_stream([("read_file", {"path": "manifest.md"})])
            if step == 3:
                proof = submission(paths=["manifest.md"])
                proof["report"]["acceptance_items"][0].update(
                    requirement=CLAUSES[0], evidence_kind="inspection"
                )
                return tool_stream([("submit_verification", proof)])
            return chat_stream()
        if owner == "Audit":
            if step == 1:
                return tool_stream([("write_file", {"path": "audit.md", "content": AUDIT_NOTE})])
            self.audit_ready.set()
            await self.finish_audit.wait()
            return tool_stream(
                [("write_file", {"path": "after-stop.md", "content": "Late response."})]
            )
        if step == 1:
            return tool_stream([("list_handoffs", {})])
        last = next(m["content"] for m in reversed(messages) if m["role"] == "tool")
        if step == 2:
            (grant,) = json.loads(last)["items"]
            return tool_stream([("read_handoff", {"handoff_id": grant["id"]})])
        if step == 3:
            self.received = json.loads(last)
            return tool_stream(
                [("write_file", {"path": "received.md", "content": self.received["text"]})]
            )
        # Permanent upstream failure for this workspace only, after its native file operation.
        self.consumer_written.set()
        return httpx2.Response(
            400,
            json={
                "error": {"type": "invalid_request_error", "message": "Packing fixture failure."}
            },
        )


async def stop_objective(client, goal, epoch):
    endpoint = f"{ROOT}/objectives/{goal}"
    version = (await client.get(endpoint)).headers["etag"]
    headers = {**key("stop-release"), "If-Match": version}
    payload = {"database_epoch": epoch}
    stopped = await client.post(endpoint + "/stop", headers=headers, json=payload)
    assert stopped.status_code == 202 and stopped.json()["intent"] == "stopped", stopped.text
    duplicate = await client.post(endpoint + "/stop", headers=headers, json=payload)
    assert duplicate.status_code == 202 and duplicate.json() == stopped.json()


async def retained_outcomes(client, goal, run_ids):
    endpoint = f"{ROOT}/objectives/{goal}"
    rows = (await tasks(client, goal))["items"]
    expected = {"Catalog": "execution_finished", "Packing": "execution_failed", "Audit": "stopped"}
    assert {r["workspace_name"]: r["state"] for r in rows} == dict.fromkeys(NAMES, "stopped")
    assert {r["workspace_name"]: r["activity"] for r in rows} == expected
    progress = (await client.get(endpoint + "/progress")).json()
    assert progress["intent"] == "stopped" and progress["activities"] == dict.fromkeys(
        expected.values(), 1
    )
    assert progress["closure"] == "open"
    assert not (await client.get(endpoint)).json().get("completion")
    for row in rows:
        item = (await client.get(f"{ROOT}/tasks/{row['id']}")).json()
        owner = row["workspace_name"]
        assert item["run_id"] == run_ids[owner]
        assert item["objective_intent"] == "stopped" and item["activity"] == expected[owner]
        (match,) = (await tasks(client, goal, activity=expected[owner]))["items"]
        assert match["id"] == row["id"]
        if owner == "Catalog":
            assert item["execution"]["delivery"]["verification_status"] == "completed"
        if owner == "Packing":
            failed = (await client.get("/api/v1/runs/" + run_ids[owner])).json()
            assert failed["reason"] and item["execution"]["reason"] == failed["reason"]
    assert (await client.get(ROOT)).json()["capacity"]["managed_executing"] == 0


async def test_failure_and_global_stop_keep_verified_failed_and_cancelled_work_distinct(tmp_path):
    project = {name: tmp_path / name / "project" for name in NAMES}
    proposals = [
        {"outcome": title, "workspace_reference": name + " desk"}
        for name, title in zip(NAMES, OUTCOMES, strict=True)
    ]
    owners = [
        {"input_revision": 1, "quote": clause, "owner_index": i, "participant_indices": [i]}
        for i, clause in enumerate(CLAUSES)
    ]
    replies = WorkspaceReplies()
    async with dispatch_service(
        tmp_path,
        proposals,
        dependencies=[link(0, 1, "Dispatch manifest")],
        source_assignments=owners,
        main_reply=replies,
        verification_requested=True,
    ) as (app, client, *_):
        spaces = {
            name: await profile(client, path, name=name, aliases=[name + " desk"])
            for name, path in project.items()
        }
        epoch = await allow_dispatch(client, window=2)
        payload = {
            "database_epoch": epoch,
            "text": "\n".join(CLAUSES),
            "execution_settings": {"permission_level": "workspace_full"},
            "file_handoffs": [
                {
                    "producer_workspace_id": spaces["Catalog"]["id"],
                    "recipient_workspace_id": spaces["Packing"]["id"],
                    "path": "manifest.md",
                    "required_result": "Dispatch manifest",
                }
            ],
        }
        created = await client.post(ROOT + "/objectives", headers=key("release"), json=payload)
        assert created.status_code == 202, created.text
        goal = created.json()["objective_id"]
        try:
            await asyncio.wait_for(
                asyncio.gather(replies.producer_ready.wait(), replies.audit_ready.wait()), 20
            )
            items = {r["workspace_name"]: r for r in (await tasks(client, goal))["items"]}
            assert {name: row["activity"] for name, row in items.items()} == {
                "Catalog": "running",
                "Packing": "waiting_dependency",
                "Audit": "running",
            }
            assert (await client.get(ROOT)).json()["capacity"]["managed_executing"] == 2
            path = f"{ROOT}/tasks/{items['Packing']['id']}"
            waiting = await client.get(path)
            headers = {**key("prioritize-packing"), "If-Match": waiting.headers["etag"]}
            priority = {"objective_id": goal, "database_epoch": epoch, "priority": "urgent"}
            promoted = await client.patch(path + "/priority", headers=headers, json=priority)
            assert promoted.status_code == 200, promoted.text
            assert (
                await client.patch(path + "/priority", headers=headers, json=priority)
            ).json() == promoted.json()
            pending = (await client.get(path)).json()
            assert (
                pending["priority"] == "urgent"
                and pending["activity"] == "waiting_dependency"
                and not pending["run_id"]
            )
            replies.publish.set()
            await asyncio.wait_for(replies.consumer_written.wait(), 25)
            failed = await wait_activity(app, client, path, "execution_failed")
            assert failed["priority"] == "urgent"
            assert replies.received["receipt_id"] and replies.received["text"] == MANIFEST
            (received,) = (await client.get(path + "/dependencies")).json()["items"]
            assert received["state"] == "read" and received["handoff"]["path"] == "manifest.md"
            assert received["handoff"]["publication_version"] == 1
            assert (
                received["handoff"]["digest"] == "sha256:" + sha256(MANIFEST.encode()).hexdigest()
            )
            details = [
                (await client.get(f"{ROOT}/tasks/{row['id']}")).json() for row in items.values()
            ]
            run_ids = {row["workspace_name"]: row["run_id"] for row in details}
            assert len(set(run_ids.values())) == 3 and None not in run_ids.values()
            assert {row["workspace_name"]: row["activity"] for row in details} == {
                "Catalog": "execution_finished",
                "Packing": "execution_failed",
                "Audit": "running",
            }
            await stop_objective(client, goal, epoch)
            replies.finish_audit.set()
            await wait_status(
                client, run_ids["Audit"], "cancelled", database=app.state.connections.business
            )
            await retained_outcomes(client, goal, run_ids)
        finally:
            replies.publish.set()
            replies.finish_audit.set()

    restart_requests = []

    def unexpected_request(request):
        restart_requests.append(request.url.path)
        return httpx2.Response(400)

    restarted = create_app(
        AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(unexpected_request)
    )
    async with restarted.router.lifespan_context(restarted), open_local(restarted) as client:
        await retained_outcomes(client, goal, run_ids)
    assert not restart_requests
    assert (project["Catalog"] / "manifest.md").read_bytes() == MANIFEST.encode()
    assert (project["Packing"] / "received.md").read_bytes() == MANIFEST.encode()
    assert (project["Audit"] / "audit.md").read_bytes() == AUDIT_NOTE.encode()
    assert not (project["Audit"] / "after-stop.md").exists()
    with closing(sqlite3.connect((tmp_path / "zeek.db").as_uri() + "?mode=ro", uri=True)) as db:
        operations = db.execute(
            "SELECT run_id, status FROM zeek_operations ORDER BY run_id"
        ).fetchall()
        assert operations == sorted((rid, "succeeded") for rid in run_ids.values())
        assert db.execute("SELECT count(*) FROM zeek_runs").fetchone()[0] == 3
        assert (
            db.execute(
                "SELECT count(*) FROM zeek_hyper_notifications WHERE purpose='final'"
            ).fetchone()[0]
            == 0
        )
