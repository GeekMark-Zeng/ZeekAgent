"""Inspect the actual input to a coordination decision and rebuild only its working context."""

import asyncio

import pytest

from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, document, planner, wait_plan, write
from tests.api.test_hyperagent_targets import register
from zeekagent.adapters.storage.api.hyperagent import PlanningJournal
from zeekagent.domain.serialization import content_digest


async def test_clear_during_planning_rebuilds_the_same_request_and_preserves_historical_sources(
    tmp_path,
):
    async with planner(tmp_path) as (_, client, calls, entered, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        original = "Reconcile the two inventory reports."
        goal = await accepted(client, epoch, original, "inventory")
        await asyncio.wait_for(entered.wait(), 8)
        route = f"{ROOT}/objectives/{goal}"
        initial = (await client.get(route)).json()
        stored = (await client.get(route + "/inputs")).json()["items"][0]
        view = await client.get(route + "/context")
        assert view.status_code == 200, view.text
        state = view.json()
        (decision,) = state["items"]
        assert decision["job_id"] == initial["planning"]["job_id"]
        assert (
            decision["decision_id"] == stored["id"] and decision["model_ref"] == "first/test-model"
        )
        assert decision["kind"] == "planning" and decision["context_epoch"] == 1
        sources_url = route + "/context/" + decision["id"] + "/sources"
        source_response = await client.get(sources_url)
        (source,) = source_response.json()["items"]
        assert (source["kind"], source["resource_id"], source["version"], source["digest"]) == (
            "user_input",
            stored["id"],
            1,
            content_digest(original),
        )
        assert source["available"] and source["included"] and original not in source_response.text
        assert len(calls) == 1

        async def clear(request_key, database=epoch):
            return await client.post(
                route + "/context/clear",
                json={"database_epoch": database},
                headers={**key(request_key), "If-Match": view.headers["etag"]},
            )

        rebuilt = await clear("clear-in-flight")
        assert rebuilt.status_code == 200, rebuilt.text
        assert rebuilt.json()["context_epoch"] == 2 and rebuilt.json()["restarted_decisions"] == 1
        assert (await clear("clear-in-flight")).json() == rebuilt.json()
        assert (await clear("new-key-with-old-version")).status_code == 412
        assert (await clear("clear-in-flight", "old-database")).status_code == 409
        release.set()
        current = await wait_plan(client, goal, "proposed")
        assert current["input_revision"] == initial["input_revision"]
        assert (
            current["control_epoch"] == initial["control_epoch"] and current["context_epoch"] == 2
        )
        assert current["planning"]["job_id"] != decision["job_id"] and len(calls) == 2
        assert all(original in str(body["messages"]) for _, body in calls)
        (new,) = (await client.get(route + "/context")).json()["items"]
        assert new["job_id"] == current["planning"]["job_id"] and new["context_epoch"] == 2
        recorded = (
            await client.get(route + "/context", params={"decision_id": stored["id"], "limit": 1})
        ).json()
        assert recorded["items"][0]["id"] == new["id"] and recorded["next_cursor"]
        older = await client.get(
            route + "/context",
            params={"decision_id": stored["id"], "limit": 1, "cursor": recorded["next_cursor"]},
        )
        assert older.json()["items"] == [decision]
        invalid = await client.get(route + "/context", params={"cursor": recorded["next_cursor"]})
        assert invalid.status_code == 400 and invalid.json()["error"]["code"] == "invalid_request"
        assert len((await client.get(route + "/inputs")).json()["items"]) == 1
        other = await accepted(client, epoch, "Read a separate catalogue.", "catalogue")
        assert (await client.get(sources_url.replace(goal, other))).status_code == 404


async def test_clear_on_a_stopped_goal_keeps_its_controls_and_never_restarts_work(tmp_path):
    async with planner(tmp_path) as (_, client, calls, entered, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "Check the list.", "list")
        await asyncio.wait_for(entered.wait(), 8)
        release.set()
        detail = await wait_plan(client, goal, "proposed")
        route = f"{ROOT}/objectives/{goal}"
        stopped = await client.post(
            route + "/stop",
            json={"database_epoch": epoch},
            headers={**key("stop"), "If-Match": f'"{detail["version"]}"'},
        )
        assert stopped.status_code == 202
        view = await client.get(route + "/context")
        assert view.status_code == 200, view.text
        result = await client.post(
            route + "/context/clear",
            json={"database_epoch": epoch},
            headers={**key("clear"), "If-Match": view.headers["etag"]},
        )
        assert result.json()["restarted_decisions"] == 0
        current = (await client.get(route)).json()
        assert (
            current["intent"] == "stopped"
            and current["control_epoch"] == stopped.json()["control_epoch"]
        )
        assert current["requirements_revision"] == stopped.json()["requirements_revision"]
        assert current["planning"] == detail["planning"] and len(calls) == 1


async def test_disabling_the_provider_after_the_receipt_prevents_the_planning_request(
    tmp_path, monkeypatch
):
    from zeekagent.adapters.storage.internal.persistence.hyperagent import context_journal

    ready, proceed = asyncio.Event(), asyncio.Event()
    record = context_journal.record_context

    async def hold_receipt(*args, **kwargs):
        await record(*args, **kwargs)
        ready.set()
        await proceed.wait()

    monkeypatch.setattr(context_journal, "record_context", hold_receipt)
    async with planner(tmp_path) as (_, client, calls, _, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "Check the dispatch plan.", "route")
        release.set()
        try:
            await asyncio.wait_for(ready.wait(), 8)
            config = document()
            config["providers"]["first"]["enabled"] = False
            write(tmp_path, config)
        finally:
            proceed.set()
        detail = await wait_plan(client, goal, ("blocked", "proposed"))
        assert detail["planning"]["status"] == "blocked" and calls == []


@pytest.mark.parametrize(
    "when",
    ["before_send", "during_authorization", "after_receipt", "during_request", "before_publish"],
)
async def test_withdrawing_a_designated_file_invalidates_the_frozen_planning_context(
    tmp_path, monkeypatch, when
):
    ready, proceed = asyncio.Event(), asyncio.Event()
    if when in ("before_send", "during_request"):
        load = PlanningJournal.sources

        async def freeze(journal, lease):
            result = await load(journal, lease)
            ready.set()
            await proceed.wait()
            return result

        monkeypatch.setattr(PlanningJournal, "sources", freeze)
    elif when in ("during_authorization", "after_receipt"):
        from zeekagent.adapters.storage.internal.persistence.hyperagent import context_journal

        record = context_journal.record_context

        async def record_after_withdrawal(*args, **kwargs):
            if when == "after_receipt":
                await record(*args, **kwargs)
            ready.set()
            await proceed.wait()
            if when == "during_authorization":
                await record(*args, **kwargs)

        monkeypatch.setattr(context_journal, "record_context", record_after_withdrawal)
    async with planner(tmp_path) as (app, client, calls, entered, release):
        if when == "before_publish":
            finish = app.state.jobs.finish

            async def publish_after_withdrawal(lease, status, **kwargs):
                if lease.job.kind == "hyper_coordination" and status == "succeeded":
                    ready.set()
                    await proceed.wait()
                return await finish(lease, status, **kwargs)

            monkeypatch.setattr(app.state.jobs, "finish", publish_after_withdrawal)
            release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        a = await register(client, tmp_path / "a" / "project")
        b = await register(client, tmp_path / "b" / "project")
        created = await client.post(
            ROOT + "/objectives",
            headers=key("files"),
            json={
                "database_epoch": epoch,
                "text": "Plan the delivery.",
                "file_handoffs": [
                    {
                        "producer_workspace_id": a["id"],
                        "recipient_workspace_id": b["id"],
                        "path": "budget-draft.csv",
                        "required_result": "Quarter totals",
                    }
                ],
            },
        )
        assert created.status_code == 202, created.text
        route = f"{ROOT}/objectives/{created.json()['objective_id']}"
        try:
            await asyncio.wait_for(ready.wait(), 8)
            if when == "during_request":
                proceed.set()
                await asyncio.wait_for(entered.wait(), 8)
            (rule,) = (await client.get(route + "/inputs")).json()["items"][0]["file_handoffs"]
            response = await client.post(
                route + "/file-handoffs/" + rule["id"] + "/withdraw",
                headers={**key("withdraw"), "If-Match": f'"{rule["version"]}"'},
                json={"database_epoch": epoch},
            )
            assert response.status_code == 200, response.text
        finally:
            proceed.set()
            release.set()
        detail = await wait_plan(client, created.json()["objective_id"], ("blocked", "proposed"))
        assert (
            detail["planning"]["status"] == "blocked"
            and detail["planning"]["reason"] == "coordination_source_changed"
        )
        count = 1 if when in ("during_request", "before_publish") else 0
        assert len(calls) == count
        receipts = (await client.get(route + "/context")).json()["items"]
        assert len(receipts) == (1 if when == "after_receipt" else count)
        if receipts:
            listed = (await client.get(f"{route}/context/{receipts[0]['id']}/sources")).json()[
                "items"
            ]
            original, removed = listed
            assert (
                original["available"]
                and removed["resource_id"] == rule["id"]
                and not removed["available"]
            )
