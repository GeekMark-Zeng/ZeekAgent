"""A published source revision must fence every consumer of its old version."""

import asyncio
import os
import secrets
import sys

import pytest
from sqlalchemy import select

from tests.api.hyperagent_version_workspaces import VersionedWorkspaces
from tests.api.test_hyperagent_dispatch import allow_dispatch, register, wait_status, wait_task
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted
from zeekagent.modules.storage.internal.persistence.hyperagent.completion import publish_completion
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import transitions


async def finished(app, client, goal, model, previous=None):
    async with asyncio.timeout(90):
        while True:
            changed = app.state.connections.business.events_committed
            page = (await client.get(ROOT + "/tasks", params={"objective_id": goal})).json()
            assert not model.errors, model.errors
            rows = page["items"]
            assert not any(r["activity"] == "execution_failed" for r in rows), rows
            if len(rows) == 3 and all(r["activity"] == "execution_finished" for r in rows):
                details = {}
                for row in rows:
                    details[row["outcome"]] = (await client.get(f"{ROOT}/tasks/{row['id']}")).json()
                if not previous or all(
                    r["run_id"] != previous[n]["run_id"] for n, r in details.items()
                ):
                    return details
            await changed.wait()


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("STUDIO_LIVE_RUNTIME") != "1",
    reason="Uses the real paired Electron host and native snapshot isolation",
)
@pytest.mark.parametrize("case", ["consumed", "offered-only", "supporting-service"])
async def test_three_workspaces_close_only_with_the_versions_actually_used(
    tmp_path, monkeypatch, case
):
    model = VersionedWorkspaces(tmp_path / "projects")
    model.reads_data = case != "offered-only"
    requested = list(model.requirements)
    if case == "supporting-service":
        requested.pop(1)
        model.claims.pop(1)
        requested[0] += f' Use the service in "{model.roots[1]}".'
        model.requirements[0] = model.claims[0]["quote"] = requested[0]
    service_dir = tmp_path / "data"
    service_dir.mkdir()
    secret = secrets.token_hex(32)
    async with model.service(service_dir, tmp_path / "browser-v1", secret) as (app, client):
        spaces = [
            await register(client, path, title)
            for path, title in zip(model.roots, model.names, strict=True)
        ]
        model.initial_files()
        epoch = await allow_dispatch(client)
        created = await client.post(
            ROOT + "/objectives",
            headers=key("versioned"),
            json={
                "database_epoch": epoch,
                "text": "\n".join(requested),
                "execution_settings": {"permission_level": "workspace_full"},
                "file_handoffs": [
                    {
                        "producer_workspace_id": spaces[i]["id"],
                        "recipient_workspace_id": spaces[i + 1]["id"],
                        "path": path,
                        "required_result": result,
                    }
                    for i, (path, result) in enumerate(
                        [("edition.txt", "Edition"), ("ledger.py", "Ledger service")]
                    )
                ],
            },
        )
        assert created.status_code == 202, created.text
        goal = created.json()["objective_id"]
        path = f"{ROOT}/objectives/{goal}"
        first = await finished(app, client, goal, model)
        checks = (await client.get(path + "/requirements")).json()["items"]
        if not model.reads_data:
            assert [item["state"] for item in checks] == ["local_verified"] * 3 + [
                "joint_evidence_required"
            ]
            assert (await client.get(path)).json()["closure"] == "open"
            assert not (await client.get(path + "/inputs")).json()["items"][0].get("completions")
            return
        assert [item["state"] for item in checks] == ["local_verified"] * (len(requested) - 1) + [
            "joint_verified"
        ]
        evidence = checks[-1]["evidence"]["joint"]
        assert evidence["source"]["producer_task_id"] == first[model.names[1]]["id"]
        assert [
            (s["producer_task_id"], s["path"], s["publication_version"])
            for s in evidence["source"]["upstream"]
        ] == [
            (first[model.names[0]]["id"], "edition.txt", 1),
        ]
        first_notice = (await client.get(path)).json()["completion"]
        if case == "supporting-service":
            # The already published service file remains usable while its owner starts a new run.
            # A plain reply from that run cannot substitute for its own accepted workspace delivery.
            model.skip_service_delivery = True
            service_run = (
                await client.get("/api/v1/runs/" + first[model.names[1]]["run_id"])
            ).json()
            retry = await client.post(
                f"/api/v1/turns/{service_run['turn_id']}/runs",
                json={"retry_of_run_id": service_run["id"]},
                headers=key("incomplete-service"),
            )
            assert retry.status_code == 202, retry.text
            await wait_status(client, retry.json()["run_id"], "succeeded")
            current = (await client.get(path)).json()
            assert current["closure"] == "open" and not current.get("completion"), current
            assert (await client.get(path + "/inputs")).json()["items"][0]["completions"] == [
                first_notice
            ]
            return
        journal = app.state.dispatcher.managed.journal
        advance = journal.reconcile_source_page

        async def hold_projection(*args, **kwargs):
            return False

        monkeypatch.setattr(journal, "reconcile_source_page", hold_projection)

        # Stop the first service exactly between projection pages, before it starts another Run.
        async def hold_revalidation(shared_limit):
            return None

        monkeypatch.setattr(journal, "next_revalidation", hold_revalidation)
        service_task = first[model.names[1]]
        old_service = (await client.get("/api/v1/runs/" + service_task["run_id"])).json()
        claim = app.state.runs.claim
        excluded_retry = None

        async def park_service_retry(owner, excluded=(), *, kind="any"):
            if excluded_retry is None:
                return None
            return await claim(owner, (*excluded, excluded_retry), kind=kind)

        monkeypatch.setattr(app.state.runs, "claim", park_service_retry)
        queued = await client.post(
            f"/api/v1/turns/{old_service['turn_id']}/runs",
            json={"retry_of_run_id": old_service["id"]},
            headers=key("retry-before-replacement"),
        )
        assert queued.status_code == 202, queued.text
        excluded_retry = queued.json()["run_id"]
        model.edition = 2
        source = first[model.names[0]]
        source_run = (await client.get("/api/v1/runs/" + source["run_id"])).json()
        retry = await client.post(
            f"/api/v1/turns/{source_run['turn_id']}/runs",
            json={"retry_of_run_id": source_run["id"]},
            headers=key("publish-edition-two"),
        )
        assert retry.status_code == 202, retry.text
        await wait_status(client, retry.json()["run_id"], "succeeded")
        service_id = first[model.names[1]]["id"]
        edge = (await client.get(f"{ROOT}/tasks/{service_id}/dependencies")).json()["items"][0]
        assert edge["handoff"]["publication_version"] == 2
        assert (await client.get(path)).json()["closure"] == "open"
        assert (await client.get(path + "/inputs")).json()["items"][0]["completions"] == [
            first_notice
        ]
        db = app.state.connections.business
        source_work = select(transitions.c.status).where(
            transitions.c.objective_id == goal,
            transitions.c.action == "recheck_handoff",
        )
        async with db.engine.connect() as conn:
            assert list(await conn.scalars(source_work)) == ["pending"]
        assert await claim("source-race-probe", kind="managed") is None
        assert (await client.get("/api/v1/runs/" + excluded_retry)).json()["status"] == "queued"
        page_task = first[model.names[2]]
        dependent = (await client.get(f"{ROOT}/tasks/{page_task['id']}/dependencies")).json()
        assert dependent["items"][0]["state"] == "review_required"
        current = (await client.get(path + "/requirements")).json()["items"]
        assert current[-1]["state"] == "evidence_stale"
        async with db.transaction() as tx:
            await publish_completion(tx, page_task["id"])
        assert (await client.get(path + "/inputs")).json()["items"][0]["completions"] == [
            first_notice
        ]
        for item in (first[model.names[1]], page_task):
            old = (await client.get("/api/v1/runs/" + item["run_id"])).json()
            stale = await client.post(
                f"/api/v1/turns/{old['turn_id']}/runs",
                json={"retry_of_run_id": old["id"]},
                headers=key("old-" + old["id"]),
            )
            assert stale.status_code == 409, stale.text
        await register(client, model.independent, "Independent review")
        free_goal = await accepted(
            client, epoch, f'Perform the independent review in "{model.independent}".', "other"
        )
        free_task = await wait_task(app, client, free_goal, "dispatched")
        free_run = (await client.get(f"{ROOT}/tasks/{free_task['id']}")).json()["run_id"]
        await wait_status(client, free_run, "succeeded")
        assert await advance(page_size=1)
        seen_changes = select(transitions.c.scope_id).where(
            transitions.c.objective_id == goal,
            transitions.c.action == "revalidate_delivery",
        )
        async with db.engine.connect() as conn:
            assert list(await conn.scalars(seen_changes)) == [service_id]
            assert list(await conn.scalars(source_work)) == ["pending"]
        assert (await client.get(f"{ROOT}/tasks/{service_id}")).json()[
            "state"
        ] == "awaiting_revalidation"
        assert (await client.get(f"{ROOT}/tasks/{page_task['id']}")).json()["run_id"] == page_task[
            "run_id"
        ]

    async with model.service(service_dir, tmp_path / "browser-v2", secret) as (app, client):
        second = await finished(app, client, goal, model, first)
        replaced = (await client.get("/api/v1/runs/" + excluded_retry)).json()
        assert replaced["status"] == "cancelled" and replaced["elapsed_ms"] == 0
        for name, old in first.items():
            assert (
                second[name]["id"],
                second[name]["session_id"],
                second[name]["development_id"],
            ) == (
                old["id"],
                old["session_id"],
                old["development_id"],
            )
        attempts = (await client.get(f"{ROOT}/tasks/{page_task['id']}/joint-attempts")).json()[
            "items"
        ]
        assert [a["source"]["publication_version"] for a in attempts] == [2, 1]
        assert [a["source"]["upstream"][0]["publication_version"] for a in attempts] == [2, 1]
        assert (
            attempts[0]["source"]["upstream"][0]["digest"]
            != attempts[1]["source"]["upstream"][0]["digest"]
        )
        final = (await client.get(path)).json()
        assert final["closure"] == "completed" and final["completion"]["id"] != first_notice["id"]
        assert final["completion"]["joint_reports"][0]["process_id"] == attempts[0]["process_id"]
        history = (await client.get(path + "/inputs")).json()["items"][0]["completions"]
        assert history == [first_notice, final["completion"]]
