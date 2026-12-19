"""Overlapping deliveries of one user input share preparation and replay its durable receipt."""

import asyncio
from contextvars import ContextVar

import pytest
from sqlalchemy import delete

from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import planner, wait_plan
from zeekagent.adapters.storage.internal.persistence.tables import idempotency
from zeekagent.domain.errors import ErrorCode, ServiceError


async def test_concurrent_retries_prepare_one_input_while_an_independent_input_proceeds(
    tmp_path, monkeypatch
):
    async with planner(tmp_path) as (app, client, _, _, release_model):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        path = ROOT + "/objectives"
        body = {"text": "Review the warehouse release.", "database_epoch": epoch}
        journal = app.state.hyperagent.objectives.planning
        load = journal.load_models
        retry_request = ContextVar("warehouse_intake", default=False)
        entered, release_lookup = asyncio.Event(), asyncio.Event()
        loads = 0

        async def gated_models():
            nonlocal loads
            if retry_request.get():
                loads += 1
                entered.set()
                await release_lookup.wait()
            return await load()

        async def post():
            marker = retry_request.set(True)
            try:
                return await client.post(path, headers=key("warehouse"), json=body)
            finally:
                retry_request.reset(marker)

        monkeypatch.setattr(journal, "load_models", gated_models)
        async with asyncio.TaskGroup() as group:
            retries = [group.create_task(post()) for _ in range(100)]
            try:
                async with asyncio.timeout(8):
                    await entered.wait()
                    independent = await client.post(
                        path, headers=key("billing"), json=body | {"text": "Review billing."}
                    )
                assert independent.status_code == 202, independent.text
            finally:
                release_lookup.set()
                release_model.set()
        results = [task.result() for task in retries]
        assert all(result.status_code == 202 for result in results)
        first = results[0].json()
        assert all(result.json() == first for result in results)
        assert independent.json()["objective_id"] != first["objective_id"]
        assert loads == 1


async def test_failed_preparation_allows_a_waiter_to_commit_after_a_peer_disconnects(
    tmp_path, monkeypatch
):
    async with planner(tmp_path) as (app, client, _, _, release_model):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        path = ROOT + "/objectives"
        body = {"text": "Review the release.", "database_epoch": epoch}
        lane = ContextVar("retrying_intake", default=False)
        journal = app.state.hyperagent.objectives.planning
        load = journal.load_models
        entered, release = asyncio.Event(), asyncio.Event()
        calls = 0

        async def fail_first():
            nonlocal calls
            if lane.get():
                calls += 1
                if calls == 1:
                    entered.set()
                    await release.wait()
                    raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Try again.", 503)
            return await load()

        async def post(started=None):
            marker = lane.set(True)
            try:
                if started is not None:
                    started.set()
                return await client.post(path, headers=key("release"), json=body)
            finally:
                lane.reset(marker)

        monkeypatch.setattr(journal, "load_models", fail_first)
        async with asyncio.TaskGroup() as group:
            first = group.create_task(post())
            await asyncio.wait_for(entered.wait(), 8)
            waiting = asyncio.Event()
            lost = group.create_task(post(waiting))
            others = [group.create_task(post()) for _ in range(3)]
            try:
                await asyncio.wait_for(waiting.wait(), 8)
                lost.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await lost
            finally:
                release.set()
                release_model.set()
        assert first.result().status_code == 503
        assert all(r.result().status_code == 202 for r in others)
        assert len({r.result().json()["input_id"] for r in others}) == 1
        assert calls == 2


async def test_pruned_input_receipt_survives_a_current_model_catalog_failure(tmp_path, monkeypatch):
    async with planner(tmp_path) as (app, client, _, _, release):
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        path = ROOT + "/objectives"
        body = {"text": "Review the warehouse release.", "database_epoch": epoch}
        headers = key("lost-response")
        accepted = await client.post(path, json=body, headers=headers)
        assert accepted.status_code == 202, accepted.text
        await wait_plan(client, accepted.json()["objective_id"], "proposed")
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(
                delete(idempotency).where(
                    idempotency.c.normalized_path == path, idempotency.c.key == "lost-response"
                )
            )

        async def offline():
            raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Model catalog is offline.", 503)

        monkeypatch.setattr(app.state.hyperagent.objectives.planning, "load_models", offline)
        fresh = await client.post(path, json=body, headers=key("fresh"))
        assert fresh.status_code == 503
        stale = await client.post(path, json=body | {"database_epoch": "previous"}, headers=headers)
        assert stale.status_code == 409
        assert stale.json()["error"]["details"]["reason"] == "database_epoch_changed"
        changed = await client.post(path, json=body | {"text": "Different work."}, headers=headers)
        assert changed.status_code == 409, changed.text
        assert changed.json()["error"]["code"] == "idempotency_conflict"
        replay = await client.post(path, json=body, headers=headers)
        assert replay.status_code == 202 and replay.json() == accepted.json()
        history = (await client.get(f"{path}/{accepted.json()['objective_id']}/inputs")).json()
        assert [row["id"] for row in history["items"]] == [accepted.json()["input_id"]]
