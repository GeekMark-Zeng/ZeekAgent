"""A visible file grant is not a receipt that the dependent execution adopted its version."""

import asyncio
import json
import sqlite3
from contextlib import closing

import pytest

from tests.api.test_hyperagent_dependencies import link, tasks
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance


@pytest.mark.parametrize("mode", ["unread", "eof", "read", "empty", "historical", "restored"])
async def test_coordinated_completion_requires_every_current_recipient_to_read_its_input(
    tmp_path, mode
):
    names = ["Orders", "Accounting", "Archive"]
    paths = [tmp_path / n / "project" for n in names]
    outcomes = [f"Record {n} findings." for n in names]
    proposals = [
        {"workspace_reference": str(path), "outcome": name}
        for path, name in zip(paths, outcomes, strict=True)
    ]
    original = [f'For "{path}": {outcome}' for path, outcome in zip(paths, outcomes, strict=True)]
    claims = [
        {"input_revision": 1, "quote": clause, "owner_index": n, "participant_indices": [n]}
        for n, clause in enumerate(original)
    ]
    files = ["orders.md", "accounts.md", "archive.md"]
    calls = [0, 0, 0]
    received = {}
    source_text = "" if mode == "empty" else "Original order"

    async def reply(body):
        messages = body["messages"]
        side = next(i for i, title in enumerate(outcomes) if title in str(messages))
        calls[side] += 1
        step = calls[side]
        reads_upstream = side == 2 or (side == 1 and mode != "unread")
        if reads_upstream and step == 1:
            return tool_stream([("list_handoffs", {})])
        if reads_upstream and step == 2:
            grants = json.loads(
                next(m["content"] for m in reversed(messages) if m["role"] == "tool")
            )
            args = {"handoff_id": grants["items"][0]["id"]}
            if side == 1 and mode == "eof":
                args["offset"] = len(source_text)
            return tool_stream([("read_handoff", args)])
        step -= 2 if reads_upstream else 0
        if step == 1:
            value = source_text if side == 0 else "Independent local work"
            if reads_upstream and not (side == 1 and mode == "eof"):
                last = next(m["content"] for m in reversed(messages) if m["role"] == "tool")
                received[side] = json.loads(last)["text"]
                value = received[side] + " checked"
            return tool_stream([("write_file", {"path": files[side], "content": value})])
        if step == 2:
            return tool_stream([("read_file", {"path": files[side]})])
        if step == 3:
            receipt = submission(paths=[files[side]])
            receipt["report"]["acceptance_items"][0].update(
                requirement=original[side], evidence_kind="inspection"
            )
            return tool_stream([("submit_verification", receipt)])
        return chat_stream()

    edges = [link(0, 1, "Order evidence"), link(1, 2, "Accounting evidence")]
    async with dispatch_service(
        tmp_path, proposals, dependencies=edges, source_assignments=claims, main_reply=reply
    ) as (
        app,
        client,
        *_,
    ):
        spaces = [
            await register(client, path, name) for path, name in zip(paths, names, strict=True)
        ]
        result = await client.post(
            ROOT + "/objectives",
            headers=key("chain"),
            json={
                "database_epoch": await allow_dispatch(client),
                "text": "\n".join(original),
                "execution_settings": {"permission_level": "workspace_full"},
                "file_handoffs": [
                    {
                        "producer_workspace_id": spaces[i]["id"],
                        "recipient_workspace_id": spaces[i + 1]["id"],
                        "path": files[i],
                        "required_result": edge["required_result"],
                    }
                    for i, edge in enumerate(edges)
                ],
            },
        )
        assert result.status_code == 202, result.text
        goal = result.json()["objective_id"]
        async with asyncio.timeout(45):
            while True:
                event = app.state.connections.business.events_committed
                rows = {t["outcome"]: t for t in (await tasks(client, goal))["items"]}
                last = rows.get(outcomes[2])
                if last and last["activity"] == "execution_finished":
                    break
                await event.wait()
        consumer = rows[outcomes[1]]["id"]
        (incoming,) = (await client.get(f"{ROOT}/tasks/{consumer}/dependencies")).json()["items"]
        adopted = mode in {"read", "empty", "historical", "restored"}
        assert incoming["state"] == ("read" if adopted else "available")
        archive = rows[outcomes[2]]["id"]
        (onward,) = (await client.get(f"{ROOT}/tasks/{archive}/dependencies")).json()["items"]
        checklist = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert all(r["state"] == "local_verified" for r in checklist)
        assert onward["state"] == "read"
        detail = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        assert detail["closure"] == ("completed" if adopted else "open")
        assert bool(detail.get("completion")) == adopted
        if adopted:
            assert received == {1: source_text, 2: source_text + " checked"}
        else:
            assert received == {2: "Independent local work"}
            saved = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
            assert not saved[0].get("completions")
        if mode == "read":
            task = (await client.get(f"{ROOT}/tasks/{consumer}")).json()
            run = (await client.get("/api/v1/runs/" + task["run_id"])).json()
            retry = await client.post(
                f"/api/v1/turns/{run['turn_id']}/runs",
                json={"retry_of_run_id": run["id"]},
                headers=key("retry-without-read"),
            )
            assert retry.status_code == 202, retry.text
            await wait_status(client, retry.json()["run_id"], "succeeded")
            (retried,) = (await client.get(f"{ROOT}/tasks/{consumer}/dependencies")).json()["items"]
            assert retried["handoff"] == incoming["handoff"]
            assert retried["state"] == "available"
    if mode == "historical":
        # An earlier publication lacked this input even though its producer's current run read it.
        with closing(sqlite3.connect(tmp_path / "zeek.db")) as database, database:
            removed = database.execute(
                "DELETE FROM zeek_hyper_publication_sources WHERE publication_id IN "
                "(SELECT id FROM zeek_hyper_output_publications WHERE work_item_id=?) "
                "AND handoff_id=?",
                (consumer, incoming["handoff"]["id"]),
            )
            assert removed.rowcount == 1
        restarted = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
        async with restarted.router.lifespan_context(restarted), open_local(restarted) as client:
            current = (await client.get(f"{ROOT}/objectives/{goal}")).json()
            assert current["closure"] == "open" and not current.get("completion")
            history = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
            assert history[0]["completions"] == [detail["completion"]]
    if mode == "restored":
        maintenance = DatabaseMaintenance(AppSettings(data_dir=tmp_path))
        backup = await asyncio.to_thread(maintenance.backup)
        envelope = await asyncio.to_thread(maintenance.restore, backup)
        await asyncio.to_thread(
            maintenance.activate, envelope.report.restore_id, envelope.review_digest
        )
        restored = create_app(maintenance.settings, start_executor=False)
        async with restored.router.lifespan_context(restored), open_local(restored) as client:
            current = (await client.get(f"{ROOT}/objectives/{goal}")).json()
            assert current["review_required"] and not current.get("completion")
            history = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
            assert history[0].get("completions") == [detail["completion"]]
