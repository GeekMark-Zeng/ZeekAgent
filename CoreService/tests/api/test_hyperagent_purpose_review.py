"""A shareable workspace report can propose a purpose, but only this user can change it."""

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import httpx2
import pytest

from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    wait_status,
)
from tests.api.test_hyperagent_objectives import key, open_local
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_task_controls import change
from tests.api.test_hyperagent_workspace_profiles import patch, profile
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.domain import serialization
from zeekagent.modules.service.bootstrap import create_app

OLD = "Quarterly reports"
NEW = "Payment reconciliation"
FINDING = "The ledger now owns the weekly settlement run."


@asynccontextmanager
async def reported_workspace(tmp_path):
    root = tmp_path / "ledger" / "project"
    reports = deque()

    async def respond(body):
        if reports:
            entry = reports.popleft()
            entry = await entry() if callable(entry) else entry
            return tool_stream([("report_to_coordinator", entry)])
        return chat_stream()

    plan = [{"outcome": "Review responsibilities", "workspace_reference": str(root)}]
    async with dispatch_service(tmp_path, plan, main_reply=respond) as (_, client, *_):
        ws = await profile(client, root, description=OLD, aliases=["Ledger"])
        epoch = await allow_dispatch(client)
        path = f"{ROOT}/workspaces/{ws['id']}/profile"
        serial = 0

        async def report(description=NEW, summary=FINDING, kind="result", *, following=()):
            nonlocal serial
            serial += 1
            reports.append({"kind": kind, "summary": summary, "workspace_purpose": description})
            reports.extend(following)
            goal = await accepted(client, epoch, f'Review "{root}".', f"evidence-{serial}")
            (work,) = await dispatched(client, goal, 1)
            await wait_status(client, work["run_id"], "succeeded")
            return work

        yield client, ws, epoch, path, report


async def test_first_purpose_lookup_checks_an_unworked_workspace_without_creating_activity(
    tmp_path,
):
    from tests.api.test_hyperagent_planning import planner

    async with planner(tmp_path) as (_, client, calls, *_):
        ws = await profile(
            client, tmp_path / "new" / "project", description=OLD, aliases=["Ledger"]
        )
        path = f"{ROOT}/workspaces/{ws['id']}/profile"
        await client.get(ROOT + "/workspaces", params={"query": "Ledger"})
        assert (await client.get(path)).json()["checked_at"] is None
        await client.get(ROOT + "/workspaces", params={"query": OLD})
        checked = (await client.get(path)).json()
        assert checked["checked_at"] and checked["state"] == "unverified"
        assert not checked["verified_source"] and not checked["suggestions"]
        await client.get(ROOT + "/workspaces", params={"query": OLD})
        assert (await client.get(path)).json() == checked
        recent = await client.get(f"{ROOT}/workspaces/{ws['id']}/activity")
        assert not recent.json()["items"] and not calls


def decision(state, suggestion, action):
    source = suggestion["source"]
    return {
        "headers": {**key(action + source["id"]), "If-Match": f'"{state["version"]}"'},
        "json": {
            "database_epoch": state["database_epoch"],
            "decision": action,
            "source_id": source["id"],
            "source_version": source["version"],
            "source_digest": source["digest"],
        },
    }


async def test_weekly_checks_resume_after_shutdown_and_check_a_dormant_workspace_only_on_lookup(
    tmp_path,
    monkeypatch,
):
    async with reported_workspace(tmp_path) as (client, ws, _, path, report):
        await report(description=OLD)
        initial = (await client.get(path)).json()
        proof = initial["verified_source"]
        assert proof["summary"] == FINDING and initial["checked_at"] is None
    stamp = datetime.fromisoformat(proof["reported_at"])
    calls = []

    async def no_model(request):
        calls.append(request.url.host)
        raise AssertionError("Directory maintenance called a model")

    for days in (6, 8, 9, 39):
        now = stamp + timedelta(days=days)
        monkeypatch.setattr(serialization, "utc_now", lambda instant=now: instant)
        app = create_app(
            AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(no_model)
        )
        async with app.router.lifespan_context(app), open_local(app) as client:
            if days == 8:
                async with asyncio.timeout(5):
                    while True:
                        changed = app.state.connections.business.events_committed
                        if (await client.get(path)).json()["checked_at"]:
                            break
                        await changed.wait()
            current = (await client.get(path)).json()
            if days == 6:
                assert current["checked_at"] is None
            else:
                assert datetime.fromisoformat(current["checked_at"]) == stamp + timedelta(days=8)
            if days == 39:
                assert current["state"] == "stale"
                await client.get(ROOT + "/workspaces", params={"query": ws["id"]})
                assert (await client.get(path)).json()["checked_at"] == current["checked_at"]
                lookup = await client.get(ROOT + "/workspaces", params={"query": OLD})
                assert [v["id"] for v in lookup.json()["items"]] == [ws["id"]]
                refreshed = (await client.get(path)).json()
                assert (
                    datetime.fromisoformat(refreshed["checked_at"]) == now
                    and refreshed["state"] == "stale"
                )
            assert current["verified_source"] == proof and current["version"] == initial["version"]
    assert not calls


async def test_confirmed_purpose_uses_the_report_version_and_survives_restart(tmp_path):
    async with reported_workspace(tmp_path) as (client, ws, _, path, report):
        work = await report()
        response = await client.get(path)
        assert response.status_code == 200, response.text
        page = response.json()
        assert page["description"] == OLD and page["state"] == "review_needed"
        (proposal,) = page["suggestions"]
        assert (proposal["description"], proposal["source"]["task_id"]) == (NEW, work["id"])
        ref = proposal["source"]
        original = (
            await client.get(f"{ROOT}/tasks/{work['id']}/reports", params={"report_id": ref["id"]})
        ).json()["items"][0]
        assert original["workspace_purpose"] == NEW and original["summary"] == FINDING
        assert original["digest"] == ref["digest"] and original["version"] == ref["version"]
        action = path + f"/suggestions/{proposal['id']}/decide"
        options = decision(page, proposal, "accept")
        receipt = await client.post(action, **options)
        assert receipt.status_code == 200, receipt.text
        assert (await client.post(action, **options)).json() == receipt.json()
        saved = (await client.get("/api/v1/workspaces/" + ws["id"])).json()
        assert saved["description"] == NEW and saved["aliases"] == ["Ledger"]
        await report()
        repeated = (await client.get(path)).json()
        assert repeated["verified_source"]["id"] == ref["id"]
    restarted = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with restarted.router.lifespan_context(restarted), open_local(restarted) as client:
        persisted = (await client.get(path)).json()
        assert persisted["state"] == "verified" and not persisted["suggestions"]
        assert persisted["verified_source"]["id"] == ref["id"]


@pytest.mark.parametrize("replacement", ["Archive operations", None])
async def test_a_revised_result_replaces_its_purpose_claim_but_preserves_both_original_reports(
    tmp_path, replacement
):
    async with reported_workspace(tmp_path) as (client, _, _, path, report):
        revised = {"kind": "result", "summary": "The team revised its handover report."}
        if replacement:
            revised["workspace_purpose"] = replacement
        work = await report(following=[revised])
        history = (await client.get(f"{ROOT}/tasks/{work['id']}/reports")).json()["items"]
        assert [r.get("workspace_purpose") for r in history] == [replacement, NEW]
        assert history[0]["digest"] != history[1]["digest"]
        current = (await client.get(path)).json()
        expected = [(replacement, history[0]["id"])] if replacement else []
        assert [(r["description"], r["source"]["id"]) for r in current["suggestions"]] == expected
        assert current["description"] == OLD


async def test_repeating_an_accepted_fact_within_the_same_run_keeps_the_original_confirmation(
    tmp_path,
):
    async with reported_workspace(tmp_path) as (client, _, _, path, report):

        async def repeat_after_acceptance():
            current = (await client.get(path)).json()
            (suggestion,) = current["suggestions"]
            endpoint = path + f"/suggestions/{suggestion['id']}/decide"
            result = await client.post(endpoint, **decision(current, suggestion, "accept"))
            assert result.status_code == 200, result.text
            return {"kind": "result", "summary": FINDING, "workspace_purpose": NEW}

        work = await report(following=[repeat_after_acceptance])
        recent, original = (await client.get(f"{ROOT}/tasks/{work['id']}/reports")).json()["items"]
        assert recent["id"] != original["id"] and recent["digest"] == original["digest"]
        current = (await client.get(path)).json()
        assert current["state"] == "verified" and current["verified_source"]["id"] == original["id"]


async def test_conflicting_claims_are_paged_and_the_user_must_decide_against_the_exact_live_source(
    tmp_path,
):
    async with reported_workspace(tmp_path) as (client, ws, epoch, path, report):
        await report()
        later = await report(
            description="Legacy archives", summary="The team inherited the archive."
        )
        first = (await client.get(path, params={"limit": 1})).json()
        second = (
            await client.get(path, params={"limit": 1, "cursor": first["next_cursor"]})
        ).json()
        assert first["state"] == second["state"] == "conflicting" and not second["next_cursor"]
        (a,), (b,) = first["suggestions"], second["suggestions"]
        assert {a["description"], b["description"]} == {NEW, "Legacy archives"}
        offered = next(entry for entry in (a, b) if entry["source"]["task_id"] == later["id"])
        endpoint = path + f"/suggestions/{offered['id']}/decide"
        wrong = decision(first, offered, "accept")
        wrong["json"]["source_digest"] = "wrong"
        assert (await client.post(endpoint, **wrong)).status_code == 409
        assert (await client.get(path)).json()["description"] == OLD
        assert (
            await client.post(endpoint, **decision(first, offered, "accept"))
        ).status_code == 200
        await change(client, f"{ROOT}/tasks/{later['id']}", "detach", epoch, "release")
        released = (await client.get(path)).json()
        assert released["description"] == "Legacy archives" and released["verified_source"] is None
        assert released["state"] == "unverified" and not released["suggestions"]
        live = (await client.get("/api/v1/workspaces/" + ws["id"])).json()
        reverted = await patch(client, live, description=OLD)
        assert reverted.status_code == 200
        assert not (await client.get(path)).json()["suggestions"]
        obsolete = await client.get(path, params={"cursor": first["next_cursor"]})
        assert obsolete.status_code == 400


@pytest.mark.parametrize("action", ["ignore", "detach", "edit"])
async def test_ignored_duplicate_or_invalidated_evidence_cannot_overwrite_a_profile(
    tmp_path, action
):
    async with reported_workspace(tmp_path) as (client, ws, epoch, path, report):
        work = await report()
        response = await client.get(path)
        assert response.status_code == 200, response.text
        page = response.json()
        (proposal,) = page["suggestions"]
        endpoint = path + f"/suggestions/{proposal['id']}/decide"
        if action == "ignore":
            assert (
                await client.post(endpoint, **decision(page, proposal, "ignore"))
            ).status_code == 200
            await report()
            assert not (await client.get(path)).json()["suggestions"]
            await report(summary="The settlement rotation was transferred to this workspace.")
            (next_proposal,) = (await client.get(path)).json()["suggestions"]
            assert next_proposal["id"] != proposal["id"]
        elif action == "detach":
            assert (
                await change(client, f"{ROOT}/tasks/{work['id']}", "detach", epoch, "remove")
            ).status_code == 202
            stale = await client.post(endpoint, **decision(page, proposal, "accept"))
            assert stale.status_code == 409 and not (await client.get(path)).json()["suggestions"]
        else:
            updated = await patch(client, ws, description="User's newer purpose")
            assert updated.status_code == 200
            assert (
                await client.post(endpoint, **decision(page, proposal, "accept"))
            ).status_code == 412
            assert not (await client.get(path)).json()["suggestions"]
        expected = "User's newer purpose" if action == "edit" else OLD
        assert (await client.get("/api/v1/workspaces/" + ws["id"])).json()[
            "description"
        ] == expected
