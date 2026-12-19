"""A user's queue preference is scoped and never grants another execution slot."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import update

from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, register, task_rows
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, wait_plan
from zeekagent.adapters.storage.api.hyperagent import DispatchJournal
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import work_items


async def test_queued_priority_is_reversible_versioned_and_scoped_to_the_current_objective(
    tmp_path,
):
    path = tmp_path / "Atlas"
    plans = [{"outcome": name, "workspace_reference": str(path)} for name in ("Count", "Inspect")]
    async with dispatch_service(tmp_path, plans, capacity=1, hold_execution=True) as (
        _,
        client,
        _,
        entered,
        _,
    ):
        await register(client, path)
        epoch = await allow_dispatch(client, 1)
        goal = await accepted(client, epoch, f'Review "{path}".', "review")
        await asyncio.wait_for(entered.wait(), 10)
        items = await task_rows(client, goal)
        (queued,) = [r for r in items if r["activity"] == "waiting_capacity"]
        (running,) = [r for r in items if r["activity"] == "running"]
        url = f"{ROOT}/tasks/{queued['id']}"
        detail = await client.get(url)
        headers = {**key("flag"), "If-Match": detail.headers["etag"]}
        payload = {"objective_id": goal, "database_epoch": epoch, "priority": "urgent"}
        saved = await client.patch(url + "/priority", headers=headers, json=payload)
        assert saved.status_code == 200, saved.text
        saved_version = saved.json()["version"]
        assert saved.json() == {
            "objective_id": goal,
            "task_id": queued["id"],
            "priority": "urgent",
            "version": queued["version"] + 1,
        }
        assert saved.headers["etag"] == f'"{saved_version}"'
        replay = await client.patch(url + "/priority", headers=headers, json=payload)
        assert replay.json() == saved.json() and replay.headers["etag"] == saved.headers["etag"]
        updated = (await client.get(url)).json()
        assert updated["priority"] == "urgent" and updated["session_id"] is None
        for field in ("control_epoch", "settings_revision", "ready_since", "permission_ceiling"):
            assert updated[field] == detail.json()[field]
        assert (await client.get(ROOT)).json()["capacity"]["available"] == 0
        group = await task_rows(client, goal)
        assert [r["id"] for r in group if r.get("priority") == "urgent"] == [queued["id"]]
        for token, scope, code in (
            ("wrong-goal", {"objective_id": "elsewhere"}, 404),
            ("old-database", {"database_epoch": "replaced"}, 409),
        ):
            rejected = await client.patch(
                url + "/priority",
                headers={**key(token), "If-Match": saved.headers["etag"]},
                json=payload | scope,
            )
            assert rejected.status_code == code
        stale = await client.patch(
            url + "/priority",
            headers={**headers, **key("stale")},
            json=payload | {"priority": "normal"},
        )
        assert stale.status_code == 412
        active = await client.patch(
            f"{ROOT}/tasks/{running['id']}/priority",
            headers={**key("running"), "If-Match": f'"{running["version"]}"'},
            json=payload,
        )
        assert active.status_code == 409
        cleared = await client.patch(
            url + "/priority",
            headers={**key("unflag"), "If-Match": saved.headers["etag"]},
            json=payload | {"priority": "normal"},
        )
        assert cleared.status_code == 200 and cleared.json()["priority"] == "normal"
        assert (await client.get(url)).json().get("priority", "normal") == "normal"


@pytest.mark.parametrize(
    ("preference", "seconds_later", "winner"),
    [
        ("urgent", 5, "Prepare the handover"),
        ("urgent", 120, "Check the other record"),
        ("prerequisite", 5, "Prepare the handover"),
        ("prerequisite", 120, "Check the other record"),
    ],
)
async def test_a_queue_preference_gives_a_bounded_lead_over_an_older_ready_peer(
    tmp_path, preference, seconds_later, winner
):
    path = tmp_path / "ledger"
    independent, producer, consumer = (
        "Check the other record",
        "Prepare the handover",
        "Verify delivery",
    )
    outcomes = (
        [independent, producer] if preference == "urgent" else [independent, producer, consumer]
    )
    plans = [{"outcome": name, "workspace_reference": str(path)} for name in outcomes]
    edges = (
        []
        if preference == "urgent"
        else [{"upstream_index": 1, "downstream_index": 2, "required_result": "The handover"}]
    )
    async with dispatch_service(tmp_path, plans, dependencies=edges) as (app, client, *_):
        await register(client, path)
        journal = DispatchJournal(app.state.connections.business)
        with patch.object(
            app.state.dispatcher.managed.journal, "reserve", AsyncMock(return_value=None)
        ):
            epoch = await allow_dispatch(client)
            goal = await accepted(client, epoch, f'Review the ledger in "{path}".', "ledger")
            await wait_plan(client, goal, "proposed")
            rows = {r["outcome"]: r for r in await task_rows(client, goal)}
            if preference == "urgent":
                row = rows[producer]
                marked = await client.patch(
                    f"{ROOT}/tasks/{row['id']}/priority",
                    headers={**key("urgent"), "If-Match": f'"{row["version"]}"'},
                    json={"objective_id": goal, "database_epoch": epoch, "priority": "urgent"},
                )
                assert marked.status_code == 200
            else:
                assert rows[consumer]["state"] == "waiting_dependency"
            oldest = datetime(2026, 1, 2, tzinfo=UTC)
            async with journal.database.transaction() as tx:
                for outcome, delta in ((independent, 0), (producer, seconds_later)):
                    await tx.connection.execute(
                        update(work_items)
                        .where(work_items.c.id == rows[outcome]["id"])
                        .values(ready_since=(oldest + timedelta(seconds=delta)).isoformat())
                    )
            seat = await journal.reserve(5)
            assert seat is not None and seat.outcome == winner
