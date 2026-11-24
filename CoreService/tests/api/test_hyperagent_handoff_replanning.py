"""A new independent duty must preserve already verified cross-workspace deliveries."""

import asyncio
import json
import os
import secrets
import sys
from contextlib import asynccontextmanager

import pytest

from tests.api.hyperagent_paired_browser import loopback_listener, paired_browser
from tests.api.hyperagent_version_workspaces import VersionedWorkspaces, tool
from tests.api.test_hyperagent_dependencies import link
from tests.api.test_hyperagent_directed_inputs import send
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import wait_plan
from tests.api.test_hyperagent_targets import placements
from tests.api.test_hyperagent_version_chain import finished
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("STUDIO_LIVE_RUNTIME") != "1",
    reason="Requires paired Chromium and the Windows snapshot runtime",
)
async def test_reordered_plan_keeps_the_actual_service_and_page_evidence_after_restart(
    tmp_path, monkeypatch
):
    model = VersionedWorkspaces(tmp_path / "projects")
    data = tmp_path / "service"
    data.mkdir()
    extra = f'Inspect the dispatch note in "{model.independent}".'
    audit = dict(outcome="Inspect the dispatch note", workspace_reference=str(model.independent))
    plans = list(model.proposals)
    claims = [dict(claim) for claim in model.claims]
    edges = [link(0, 1, "Edition"), link(1, 2, "Ledger service")]
    planner_calls, native_calls = [], []
    audit_count = 0

    def plan(prompt):
        planner_calls.append(prompt)
        return dict(
            summary="Coordinate the release",
            proposals=plans,
            dependencies=edges,
            source_assignments=claims,
        )

    async def respond(body):
        nonlocal audit_count
        text = json.dumps(body["messages"])
        if audit["outcome"] not in text:
            native_calls.append(text)
            return await model.reply(body)
        audit_count += 1
        if audit_count == 1:
            return tool("read_file", path="dispatch.txt")
        if audit_count == 2:
            proof = submission(paths=["dispatch.txt"])
            proof["report"]["acceptance_items"][0].update(
                requirement=extra, evidence_kind="inspection"
            )
            return tool("submit_verification", **proof)
        return chat_stream()

    secret = secrets.token_hex(32)

    @asynccontextmanager
    async def service(browser_dir):
        with loopback_listener() as listener:
            async with (
                dispatch_service(
                    data,
                    plans,
                    planning_reply=plan,
                    main_reply=respond,
                    verification_requested=True,
                    browser_host_secret=secret,
                    port=listener.getsockname()[1],
                ) as (app, client, *_),
                paired_browser(app, browser_dir, secret, listener),
            ):
                yield app, client

    async with service(tmp_path / "browser") as (app, client):
        spaces = [
            await register(client, path, name)
            for path, name in zip(model.roots, model.names, strict=True)
        ]
        await register(client, model.independent, "Dispatch")
        (model.independent / "dispatch.txt").write_text("Ready to dispatch.", encoding="utf-8")
        model.initial_files()
        epoch = await allow_dispatch(client)
        created = await client.post(
            ROOT + "/objectives",
            headers=key("release"),
            json={
                "database_epoch": epoch,
                "text": "\n".join(model.requirements),
                "execution_settings": {"permission_level": "workspace_full"},
                "file_handoffs": [
                    dict(
                        producer_workspace_id=spaces[i]["id"],
                        recipient_workspace_id=spaces[i + 1]["id"],
                        path=name,
                        required_result=edges[i]["required_result"],
                    )
                    for i, name in enumerate(("edition.txt", "ledger.py"))
                ],
            },
        )
        assert created.status_code == 202, created.text
        goal = created.json()["objective_id"]
        url = f"{ROOT}/objectives/{goal}"
        original = await finished(app, client, goal, model)
        initial = (await client.get(url)).json()["completion"]
        checklist = (await client.get(url + "/requirements")).json()["items"]
        assert [r["state"] for r in checklist] == ["local_verified"] * 3 + ["joint_verified"]
        checks = {r["text"]: r["evidence"] for r in checklist}
        joint = checklist[-1]["evidence"]["joint"]
        calls_before = len(native_calls)

        order = (2, 3, 0, 1)
        plans[:] = [[*model.proposals, audit][i] for i in order]
        for claim in claims:
            claim.update(
                owner_index=order.index(claim["owner_index"]),
                participant_indices=sorted(order.index(i) for i in claim["participant_indices"]),
            )
        claims.append(dict(input_revision=2, quote=extra, owner_index=1, participant_indices=[1]))
        edges[:] = [link(2, 3, "Edition"), link(3, 0, "Ledger service")]
        accepted = await send(client, goal, epoch, extra, "dispatch")
        assert await send(client, goal, epoch, extra, "dispatch") == accepted
        await wait_plan(client, goal, "proposed")
        placed = (await placements(client, goal))["items"]
        assert [placed[order.index(i)]["work_item_id"] for i in range(3)] == [
            original[name]["id"] for name in model.names
        ]
        async with asyncio.timeout(20):
            while True:
                committed = app.state.connections.business.events_committed
                detail = (await client.get(url)).json()
                if detail["closure"] == "completed":
                    break
                await committed.wait()
        final = detail["completion"]
        assert final["id"] != initial["id"] and final["outcome_count"] == 5
        assert final["joint_reports"] == initial["joint_reports"]
        assert len(planner_calls) == 2 and len(native_calls) == calls_before
        assert "ledger.py" in planner_calls[-1] and "edition.txt" in planner_calls[-1]
        assert "Dock ledger 73" not in planner_calls[-1]
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 4

    async with service(tmp_path / "reopened-browser") as (app, client):
        assert (await client.get(url)).json()["completion"] == final
        rows = (await client.get(url + "/requirements")).json()["items"]
        assert {r["text"]: r["evidence"] for r in rows if r["text"] != extra} == checks
        assert [row["state"] for row in rows] == ["local_verified"] * 3 + [
            "joint_verified",
            "local_verified",
        ]
        for name, source in zip(
            model.names[1:], [joint["source"]["upstream"][0], joint["source"]], strict=True
        ):
            (row,) = (await client.get(f"{ROOT}/tasks/{original[name]['id']}/dependencies")).json()[
                "items"
            ]
            assert row["state"] == "read" and row["handoff"]["id"] == source["handoff_id"]
        history = (await client.get(url + "/inputs")).json()["items"]
        first = next(i for i in history if i["input_revision"] == 1)
        assert first["completions"] == [initial] and all(
            r["status"] == "active" for r in first["file_handoffs"]
        )
        model.edition = 2
        producer = original[model.names[0]]
        previous = (await client.get("/api/v1/runs/" + producer["run_id"])).json()
        optional = "Optional: include a printed inventory cover."
        journal = app.state.dispatcher.managed.journal
        advance = journal.reconcile_source_page

        async def park(*args, **kwargs):
            return None

        with monkeypatch.context() as held:
            held.setattr(journal, "reconcile_source_page", park)
            held.setattr(journal, "next_revalidation", park)
            retried = await client.post(
                f"/api/v1/turns/{previous['turn_id']}/runs",
                headers=key("publish-new-edition"),
                json={"retry_of_run_id": previous["id"]},
            )
            assert retried.status_code == 202, retried.text
            await wait_status(
                client,
                retried.json()["run_id"],
                "succeeded",
                database=app.state.connections.business,
            )
            assert await advance(page_size=1)
            assert not (await client.get(url)).json().get("completion")
            claims.append(
                dict(input_revision=3, quote=optional, owner_index=None, participant_indices=[])
            )
            await send(client, goal, epoch, optional, "optional-cover")
            await wait_plan(client, goal, "proposed")
            # The next native page processes the indirect consumer after the revised plan commits.
            assert await advance(page_size=1)
        app.state.connections.business.run_queue_changed.set()
        async with asyncio.timeout(85):
            while True:
                changed = app.state.connections.business.events_committed
                updated = (await client.get(url)).json()
                assert not model.errors, model.errors
                if updated.get("completion") and updated["completion"]["id"] != final["id"]:
                    break
                await changed.wait()
        assert (
            updated["completion"]["outcome_count"] == 5
            and updated["completion"]["unverified_optional_count"] == 1
        )
        renewed = {r["text"]: r for r in (await client.get(url + "/requirements")).json()["items"]}
        fresh = renewed[model.requirements[-1]]["evidence"]["joint"]
        assert fresh["process_id"] != joint["process_id"]
        assert (
            fresh["source"]["publication_version"]
            == fresh["source"]["upstream"][0]["publication_version"]
            == 2
        )
        assert fresh["source"]["handoff_id"] != joint["source"]["handoff_id"]
        assert renewed[extra]["evidence"] == rows[-1]["evidence"]
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 4
        rule = first["file_handoffs"][0]
        revoked = await client.post(
            f"{url}/file-handoffs/{rule['id']}/withdraw",
            headers={**key("withdraw-original"), "If-Match": f'"{rule["version"]}"'},
            json={"database_epoch": epoch},
        )
        assert revoked.status_code == 200, revoked.text
        current = (await client.get(url)).json()
        assert current["closure"] == "open" and not current.get("completion")
        verified = {r["text"]: r for r in (await client.get(url + "/requirements")).json()["items"]}
        assert (
            verified[model.requirements[-1]]["state"] == "evidence_stale"
            and verified[extra]["state"] == "local_verified"
        )
