"""Durable coordinator inputs retain their identity across retry, control and restart."""

import asyncio

import httpx
import pytest
from sqlalchemy import delete, func, select, update

from tests.api.contracts import assert_design_schema
from tests.api.test_artifacts import app as app
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.persistence.event_log import EventLog, EventScope
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import objectives
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.tables import idempotency

ROOT = "/api/v1/hyperagent"


def key(value):
    return {"Idempotency-Key": value}


async def enable_coordination(http):
    state = await http.get(ROOT)
    assert state.status_code == 200
    if not state.json()["enabled"]:
        enabled = await http.patch(
            ROOT,
            json={"database_epoch": state.json()["database_epoch"], "enabled": True},
            headers={**key("test-user-enables-coordination"), "If-Match": state.headers["etag"]},
        )
        assert enabled.status_code == 200 and enabled.json()["enabled"], enabled.text


@pytest.fixture
async def client(app):
    async with open_local(app) as http:
        await enable_coordination(http)
        yield http


@pytest.mark.parametrize("legacy", [False, True], ids=["new", "earlier-record"])
@pytest.mark.parametrize(
    "wording", ['For "{path}": {action}', "\u5728\u201c{path}\u201d\u4e2d{action}"]
)
async def test_history_distinguishes_actions_that_follow_the_same_long_workspace_path(
    app, client, legacy, wording
):
    path = "C:/" + "long-warehouse-directory/" * 7 + "CargoLedger"
    epoch = (await client.get(ROOT)).json()["database_epoch"]
    originals = {}
    for action in ("Inspect arrival counts.", "Review unpaid invoices."):
        message = wording.format(path=path, action=action)
        accepted = await client.post(
            ROOT + "/objectives",
            headers=key(action),
            json={"database_epoch": epoch, "text": message},
        )
        assert accepted.status_code == 202, accepted.text
        goal = accepted.json()["objective_id"]
        originals[goal] = (action, message)
        if legacy:
            async with app.state.connections.business.transaction() as tx:
                await tx.connection.execute(
                    update(objectives).where(objectives.c.id == goal).values(title=message[:120])
                )
    rows = (await client.get(ROOT + "/objectives")).json()["items"]
    assert len(rows) == 2 and len({r["title"] for r in rows}) == 2
    for r in rows:
        action, message = originals[r["id"]]
        assert action in r["title"] and "CargoLedger" in r["title"] and len(r["title"]) <= 120
        endpoint = f"{ROOT}/objectives/{r['id']}"
        assert (await client.get(endpoint)).json()["title"] == r["title"]
        history = (await client.get(endpoint + "/inputs")).json()["items"]
        assert history[0]["text"] == message


async def test_pause_is_admitted_while_exclusive_maintenance_is_still_waiting(app, client):
    epoch = (await client.get(ROOT)).json()["database_epoch"]
    created = await client.post(
        ROOT + "/objectives",
        json={"database_epoch": epoch, "text": "Review handoff"},
        headers=key("create"),
    )
    path = ROOT + "/objectives/" + created.json()["objective_id"] + "/pause"
    gate = app.state.connections.business.maintenance
    waiting = asyncio.Event()

    async def maintenance():
        waiting.set()
        async with gate.reclaim():
            pass

    async with asyncio.TaskGroup() as group:
        async with gate.use():
            group.create_task(maintenance())
            await waiting.wait()
            result = await asyncio.wait_for(
                client.post(
                    path,
                    json={"database_epoch": epoch},
                    headers={**key("pause"), "If-Match": '"1"'},
                ),
                timeout=1,
            )
            assert result.status_code == 202 and result.json()["intent"] == "paused"


async def test_original_receipts_survive_cache_pruning_without_republishing_user_input(app, client):
    service = app.state.connections.business
    log, scope = EventLog(service), EventScope()
    cursor = await log.start(scope, cursor=None, initial="tail")
    epoch = (await client.get(ROOT)).json()["database_epoch"]
    path = ROOT + "/objectives"
    first = {"database_epoch": epoch, "text": "Private original wording"}
    submitted = await client.post(path, json=first, headers=key("initial"))
    assert submitted.status_code == 202
    identity = submitted.json()["objective_id"]
    follow = path + "/" + identity + "/inputs"
    second = {
        **first,
        "text": "Keep provenance",
        "execution_settings": {"permission_level": "workspace_readonly"},
    }
    appended = await client.post(follow, json=second, headers=key("follow"))
    assert appended.status_code == 202
    published = await log.read(scope, cursor)
    events = [event for event in published.events if event.type.startswith("hyper.")]
    assert [event.type for event in events] == [
        "hyper.input.changed",
        "hyper.objective.changed",
    ] * 2
    for event in events:
        assert event.payload["objective_id"] == identity
        assert event.run_id is None and event.session_id is None
        assert_design_schema("ServerEvent", event.model_dump(mode="json"))
    async with service.transaction() as tx:
        await tx.connection.execute(
            delete(idempotency).where(idempotency.c.normalized_path.in_((path, follow)))
        )
    for route, body, token, expected in [
        (path, first, "initial", submitted),
        (follow, second, "follow", appended),
    ]:
        replay = await client.post(route, json=body, headers=key(token))
        assert (replay.status_code, replay.json()) == (202, expected.json())
    assert (await client.post(follow, json=first, headers=key("initial"))).status_code == 409
    assert (await client.get(path + "/" + identity)).json()["input_revision"] == 2
    assert not (await log.read(scope, published.cursor)).events


async def test_goal_acceptance_replays_only_in_same_epoch_and_persists_its_unassigned_requirement(
    app, client
):
    state = await client.get(ROOT)
    assert state.status_code == 200
    assert state.json()["dispatch_enabled"] is False
    epoch = state.json()["database_epoch"]
    body = {
        "database_epoch": epoch,
        "text": "  Compare both workspaces and verify the shared result.\n",
    }
    path = ROOT + "/objectives"
    results = await asyncio.gather(
        *(client.post(path, json=body, headers=key("create")) for _ in range(2))
    )
    assert [r.status_code for r in results] == [202, 202]
    assert results[0].json() == results[1].json()
    identity = results[0].json()["objective_id"]
    detail = (await client.get(f"{path}/{identity}")).json()
    assert detail["input_revision"] == detail["requirements_revision"] == 1
    assert detail["intent"] == "active" and detail["closure"] == "open"
    assert detail["unassigned_required"] == 1 and detail["work_item_count"] == 0
    first = (await client.get(f"{path}/{identity}/inputs")).json()["items"]
    assert [(v["issuer_kind"], v["text"], v["input_revision"]) for v in first] == [
        ("user", body["text"], 1)
    ]
    assert (
        await client.post(path, json={**body, "text": "Other"}, headers=key("create"))
    ).status_code == 409
    stale = await client.post(path, json={**body, "database_epoch": "stale"}, headers=key("create"))
    assert stale.status_code == 409
    assert stale.json()["error"]["details"]["reason"] == "database_epoch_changed"
    assert (
        await client.post(path, json={**body, "issuer_kind": "coordinator"}, headers=key("spoof"))
    ).status_code == 422
    async with app.state.connections.engine.connect() as connection:
        assert [
            await connection.scalar(select(func.count()).select_from(t)) for t in (runs, jobs)
        ] == [0, 0]


async def test_objective_and_followups_reopen_after_service_restart(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    first = create_app(settings, start_executor=False)
    async with first.router.lifespan_context(first), open_local(first) as client:
        await enable_coordination(client)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        path = ROOT + "/objectives"
        accepted = await client.post(
            path, json={"text": "Review contracts", "database_epoch": epoch}, headers=key("one")
        )
        assert accepted.status_code == 202
        item = path + "/" + accepted.json()["objective_id"]
        replies = await asyncio.gather(
            *(
                client.post(
                    item + "/inputs",
                    json={"text": text, "database_epoch": epoch},
                    headers=key(text),
                )
                for text in ("Include payments", "Keep the audit trail")
            )
        )
        assert sorted(r.json()["input_revision"] for r in replies) == [2, 3]
    reopened = create_app(settings, start_executor=False)
    async with reopened.router.lifespan_context(reopened), open_local(reopened) as client:
        assert (await client.get(ROOT)).json()["database_epoch"] == epoch
        assert [v["id"] for v in (await client.get(path)).json()["items"]] == [item.split("/")[-1]]
        page = (await client.get(item + "/inputs", params={"limit": 2})).json()
        older = (await client.get(item + "/inputs", params={"cursor": page["next_cursor"]})).json()
        assert [v["input_revision"] for v in page["items"] + older["items"]] == [3, 2, 1]
        assert {v["text"] for v in page["items"] + older["items"]} == {
            "Review contracts",
            "Include payments",
            "Keep the audit trail",
        }
        assert (await client.get(item)).json()["input_revision"] == 3


def open_local(application):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(application),
        base_url=f"http://127.0.0.1:{application.state.settings.port}",
    )


async def test_pause_resume_and_stop_fence_queued_inputs_and_stale_controls(client):
    epoch = (await client.get(ROOT)).json()["database_epoch"]
    body = {"database_epoch": epoch}
    receipt = await client.post(
        ROOT + "/objectives", json={**body, "text": "Retain the plan"}, headers=key("start")
    )
    path = ROOT + "/objectives/" + receipt.json()["objective_id"]

    async def control(action, version, token):
        return await client.post(
            path + "/" + action, json=body, headers={**key(token), "If-Match": f'"{version}"'}
        )

    paused = await control("pause", 1, "pause")
    assert paused.status_code == 202 and paused.json()["control_epoch"] == 2
    assert (await control("pause", 1, "pause")).json() == paused.json()
    assert (await control("resume", 1, "stale")).status_code == 412
    held = await client.post(
        path + "/inputs", json={**body, "text": "A followup"}, headers=key("followup")
    )
    assert held.status_code == 202
    assert {v["delivery_state"] for v in (await client.get(path + "/inputs")).json()["items"]} == {
        "held"
    }
    resumed = await control("resume", held.json()["version"], "resume")
    assert resumed.json()["intent"] == "active" and resumed.json()["control_epoch"] == 3
    assert {v["delivery_state"] for v in (await client.get(path + "/inputs")).json()["items"]} == {
        "pending"
    }
    stopped = await control("stop", resumed.json()["version"], "stop")
    assert stopped.json()["intent"] == "stopped" and stopped.json()["control_epoch"] == 4
    assert (await client.get(path)).json()["closure"] == "open"
    assert {v["delivery_state"] for v in (await client.get(path + "/inputs")).json()["items"]} == {
        "cancelled"
    }


async def test_restored_objective_requires_review_after_activation_and_refuses_pre_restore_requests(
    tmp_path,
):
    from zeekagent.modules.service.internal.application.database_maintenance import (
        DatabaseMaintenance,
    )

    settings = AppSettings(data_dir=tmp_path)
    maintenance = DatabaseMaintenance(settings)
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        await enable_coordination(client)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        original = {"database_epoch": epoch, "text": "Original request"}
        accepted = await client.post(ROOT + "/objectives", json=original, headers=key("same"))
        identity = accepted.json()["objective_id"]
        path = ROOT + "/objectives/" + identity
    backup = await asyncio.to_thread(maintenance.backup)
    later = create_app(settings, start_executor=False)
    async with later.router.lifespan_context(later), open_local(later) as client:
        stopped = await client.post(
            path + "/stop",
            json={"database_epoch": epoch},
            headers={**key("stop"), "If-Match": '"1"'},
        )
        assert stopped.status_code == 202
    envelope = await asyncio.to_thread(maintenance.restore, backup)
    assert envelope.report.held_objective_ids == [identity]
    await asyncio.to_thread(
        maintenance.activate, envelope.report.restore_id, envelope.review_digest
    )
    restored = create_app(settings, start_executor=False)
    async with restored.router.lifespan_context(restored), open_local(restored) as client:
        new_epoch = (await client.get(ROOT)).json()["database_epoch"]
        assert new_epoch != epoch
        detail = (await client.get(path)).json()
        assert detail["review_required"] and detail["control_epoch"] > 1
        assert detail["intent"] == "stopped"
        review = (await client.get(path + "/restore-review")).json()
        assert review["restore_id"] == envelope.report.restore_id
        assert review["database_epoch"] == new_epoch and review["comparison"] == "matched"
        assert (review["backup_intent"], review["last_known_intent"]) == ("active", "stopped")
        assert review["eligibility"] == "stopped" and review["items"] == []
        assert (await client.get(path + "/inputs")).json()["items"][0]["delivery_state"] == "held"
        stale = await client.post(ROOT + "/objectives", json=original, headers=key("same"))
        assert (
            stale.status_code == 409
            and stale.json()["error"]["details"]["reason"] == "database_epoch_changed"
        )
        duplicate = await client.post(
            ROOT + "/objectives",
            json={**original, "database_epoch": new_epoch},
            headers=key("same"),
        )
        assert duplicate.status_code == 409
        assert len((await client.get(ROOT + "/objectives")).json()["items"]) == 1
        blocked = await client.post(
            path + "/resume",
            json={"database_epoch": new_epoch},
            headers={**key("resume"), "If-Match": f'"{detail["version"]}"'},
        )
        assert (
            blocked.status_code == 409
            and blocked.json()["error"]["details"]["reason"] == "recovery_review_required"
        )
