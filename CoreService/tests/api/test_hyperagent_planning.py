"""The global coordinator uses user model routes and fences its native planning jobs."""

import asyncio
import json
from contextlib import asynccontextmanager

import httpx2
from sqlalchemy import func, select

from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_session_starts import wait_job
from tests.integrations.test_models import binding
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance
from zeekagent.modules.storage.api.run_tables import runs


def document(default="first/test-model"):
    providers = {}
    for name in ("first", "second"):
        definition = binding("openai_chat").provider.model_dump(mode="json")
        definition.update(name=name, base_url=f"https://{name}.example.test/v1")
        definition["model_profiles"][0].update(
            context_window_tokens=65536, structured_output=False, tool_calling=False
        )
        providers[name] = {"enabled": True, "definition": definition}
    return {"settings": {"default_model_ref": default}, "providers": providers}


def write(root, value):
    (root / "config.yaml").write_text(json.dumps(value), encoding="utf-8")


async def choose(client, state, reference, token):
    return await client.patch(
        ROOT,
        json={"database_epoch": state["database_epoch"], "coordinator_model_ref": reference},
        headers={**key(token), "If-Match": f'"{state["config_revision"]}"'},
    )


async def test_global_selection_is_versioned_persistent_and_never_uses_a_workspace_model(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    config = document()
    write(tmp_path, config)
    workspace = tmp_path / "project"
    (workspace / ".zeek").mkdir(parents=True)
    private = config["providers"]["first"]["definition"] | {"name": "project-only"}
    write(
        workspace / ".zeek",
        {"providers": {"project-only": {"enabled": True, "definition": private}}},
    )
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        registered = await client.post(
            "/api/v1/workspaces", json={"root_path": str(workspace)}, headers=key("project")
        )
        assert registered.status_code == 201
        response = await client.get(ROOT)
        state = response.json()
        assert response.headers["etag"] == f'"{state["config_revision"]}"'
        assert (state["model_source"], state["effective_model_ref"]) == (
            "user_default",
            "first/test-model",
        )
        assert (
            await choose(client, state, "project-only/test-model", "private")
        ).status_code == 404
        selected = await choose(client, state, "second/test-model", "choose")
        assert selected.status_code == 200, selected.text
        assert (
            await choose(client, state, "second/test-model", "choose")
        ).json() == selected.json()
        assert (await choose(client, state, None, "stale")).status_code == 412
    config["providers"]["second"]["enabled"] = False
    write(tmp_path, config)
    restarted = create_app(settings, start_executor=False)
    async with restarted.router.lifespan_context(restarted), open_local(restarted) as client:
        unavailable = (await client.get(ROOT)).json()
        assert unavailable["coordinator_model_ref"] == "second/test-model"
        assert (
            unavailable["model_source"] == "explicit"
            and unavailable["model_status"] == "unavailable"
        )
        assert unavailable["effective_model_ref"] is None
        config["providers"]["second"].update(enabled=True, id="replacement")
        write(tmp_path, config)
        replaced = (await client.get(ROOT)).json()
        assert replaced["model_reason"] == "coordinator_binding_changed"
        assert replaced["effective_model_ref"] is None
        cleared = await choose(client, unavailable, None, "follow-default")
        assert cleared.json()["effective_model_ref"] == "first/test-model"


@asynccontextmanager
async def planner(
    root,
    proposals=None,
    *,
    dependencies=(),
    source_assignments=None,
    settings=None,
    summary_for=None,
):
    write(root, document())
    calls = []
    entered, release = asyncio.Event(), asyncio.Event()

    async def respond(request):
        payload = json.loads(request.content)
        calls.append((request.url.host, payload))
        entered.set()
        await release.wait()
        result = {
            "summary": summary_for(payload) if summary_for else "Split the delivery",
            "proposals": proposals
            if proposals is not None
            else [{"outcome": "Verify the local report", "workspace_reference": None}],
        }
        if dependencies is not None:
            result["dependencies"] = list(dependencies)
        if source_assignments is not None:
            result["source_assignments"] = source_assignments
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=json_stream(result).encode()
        )

    first_start = not (root / "zeek.db").exists()
    app = create_app(
        settings or AppSettings(data_dir=root), model_transport=httpx2.MockTransport(respond)
    )
    async with app.router.lifespan_context(app), open_local(app) as client:
        try:
            if first_start:
                await enable_coordination(client)
            yield app, client, calls, entered, release
        finally:
            release.set()


async def accepted(client, epoch, message, token):
    result = await client.post(
        ROOT + "/objectives", json={"database_epoch": epoch, "text": message}, headers=key(token)
    )
    assert result.status_code == 202, result.text
    return result.json()["objective_id"]


async def wait_plan(client, identity, status):
    accepted_statuses = (status,) if isinstance(status, str) else status
    async with asyncio.timeout(8):
        while True:
            detail = (await client.get(f"{ROOT}/objectives/{identity}")).json()
            if detail.get("planning") and detail["planning"]["status"] in accepted_statuses:
                return detail
            await asyncio.sleep(0.02)


async def test_native_plan_keeps_its_accepted_model_and_creates_no_project_run(tmp_path):
    async with planner(tmp_path) as (app, client, calls, entered, release):
        state = (await client.get(ROOT)).json()
        original = "Review the local report together."
        first = await accepted(client, state["database_epoch"], original, "first")
        await asyncio.wait_for(entered.wait(), 8)
        in_flight = (await client.get(f"{ROOT}/objectives/{first}")).json()["planning"]
        assert "responded_at" not in in_flight
        switched = await choose(client, state, "second/test-model", "switch")
        assert switched.status_code == 200
        second = await accepted(client, state["database_epoch"], "A separate objective.", "second")
        assert await accepted(client, state["database_epoch"], original, "first") == first
        release.set()
        first_detail, second_detail = await asyncio.gather(
            wait_plan(client, first, "proposed"), wait_plan(client, second, "proposed")
        )
        for detail, model in [
            (first_detail, "first/test-model"),
            (second_detail, "second/test-model"),
        ]:
            assert detail["planning"]["model_ref"] == model
            job = (await client.get(f"/api/v1/jobs/{detail['planning']['job_id']}")).json()
            assert detail["planning"]["responded_at"] == job["updated_at"]
            history = await client.get(
                f"{ROOT}/objectives/{detail['id']}/inputs", params={"plan_view": "summary"}
            )
            assert history.json()["items"][0]["planning"]["responded_at"] == job["updated_at"]
            assert (
                detail["planning"]["plan"]["proposals"][0]["outcome"] == "Verify the local report"
            )
            assert detail["work_item_count"] == 0 and detail["closure"] == "open"
        assert [host for host, _ in calls] == ["first.example.test", "second.example.test"]
        assert original in json.dumps(calls[0][1]) and original not in json.dumps(calls[1][1])
        assert all(not request.get("tools") for _, request in calls)
        async with app.state.connections.business.engine.connect() as connection:
            assert await connection.scalar(select(func.count()).select_from(runs)) == 0


async def test_stop_fences_an_inflight_coordination_result(tmp_path):
    async with planner(tmp_path) as (app, client, calls, entered, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        identity = await accepted(client, epoch, "Check both reports", "start")
        await asyncio.wait_for(entered.wait(), 8)
        path = f"{ROOT}/objectives/{identity}"
        detail = await client.get(path)
        job_id = detail.json()["planning"]["job_id"]
        stop = await client.post(
            path + "/stop",
            headers={**key("stop"), "If-Match": detail.headers["etag"]},
            json={"database_epoch": epoch},
        )
        assert stop.status_code == 202
        release.set()
        await wait_job(client, job_id, states=("succeeded", "cancelled"))
        current = (await client.get(path)).json()
        assert current["intent"] == "stopped" and current["planning"]["plan"] is None
        assert len(calls) == 1 and current["work_item_count"] == 0


async def test_later_input_keeps_provenance_and_cannot_forward_history_to_another_provider(
    tmp_path,
):
    async with planner(tmp_path) as (_, client, calls, _, release):
        release.set()
        state = (await client.get(ROOT)).json()
        epoch = state["database_epoch"]
        first = "Inspect the original local report."
        identity = await accepted(client, epoch, first, "original")
        await wait_plan(client, identity, "proposed")
        path = f"{ROOT}/objectives/{identity}/inputs"
        appended = await client.post(
            path,
            json={"database_epoch": epoch, "text": "Also inspect totals."},
            headers=key("followup"),
        )
        assert appended.status_code == 202
        detail = await wait_plan(client, identity, "proposed")
        assert detail["input_revision"] == 2 and first in json.dumps(calls[-1][1])
        assert (await choose(client, state, "second/test-model", "switch")).status_code == 200
        appended = await client.post(
            path,
            json={"database_epoch": epoch, "text": "Revisit the plan."},
            headers=key("new-route"),
        )
        assert appended.status_code == 202
        blocked = await wait_plan(client, identity, "blocked")
        assert blocked["planning"]["reason"] == "required_source_route_denied"
        assert [host for host, _ in calls] == ["first.example.test", "first.example.test"]


async def test_removed_model_is_blocked_at_actual_send_after_waiting_for_capacity(tmp_path):
    async with planner(tmp_path) as (app, client, calls, _, release):
        release.set()
        state = (await client.get(ROOT)).json()
        capacity = app.state.memory_extraction.model.capacity
        for _ in range(app.state.settings.limits.concurrent_model_requests):
            await capacity.acquire()
        try:
            identity = await accepted(
                client, state["database_epoch"], "Review the report", "waiting"
            )
            await wait_plan(client, identity, "planning")
            config = document()
            config["providers"]["first"]["definition"]["model_profiles"] = []
            write(tmp_path, config)
        finally:
            for _ in range(app.state.settings.limits.concurrent_model_requests):
                capacity.release()
        detail = await wait_plan(client, identity, "blocked")
        assert detail["planning"]["reason"] and not calls


async def test_revocation_while_the_model_is_answering_withholds_its_proposal(tmp_path):
    async with planner(tmp_path) as (_, client, calls, entered, release):
        state = (await client.get(ROOT)).json()
        identity = await accepted(client, state["database_epoch"], "Check the report", "request")
        await asyncio.wait_for(entered.wait(), 8)
        config = document()
        config["providers"]["first"]["enabled"] = False
        write(tmp_path, config)
        release.set()
        job = (await client.get(f"{ROOT}/objectives/{identity}")).json()["planning"]["job_id"]
        await wait_job(client, job)
        detail = (await client.get(f"{ROOT}/objectives/{identity}")).json()
        assert (detail["planning"]["status"], detail["planning"]["plan"]) == ("blocked", None)
        assert len(calls) == 1 and detail["work_item_count"] == 0


async def test_pause_then_multiple_inputs_resumes_only_latest_decision(tmp_path):
    async with planner(tmp_path) as (_, client, calls, entered, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        identity = await accepted(client, epoch, "Compare results", "original")
        await asyncio.wait_for(entered.wait(), 8)
        path = f"{ROOT}/objectives/{identity}"

        async def control(action):
            current = await client.get(path)
            response = await client.post(
                path + "/" + action,
                json={"database_epoch": epoch},
                headers={**key(action), "If-Match": current.headers["etag"]},
            )
            assert response.status_code == 202, response.text

        await control("pause")
        for token in ("Include totals", "Compare the counts"):
            appended = await client.post(
                path + "/inputs", json={"database_epoch": epoch, "text": token}, headers=key(token)
            )
            assert appended.status_code == 202
        assert len(calls) == 1
        release.set()
        await control("resume")
        detail = await wait_plan(client, identity, "proposed")
        assert detail["planning"]["input_revision"] == 3
        states = [
            row["delivery_state"] for row in (await client.get(path + "/inputs")).json()["items"]
        ]
        assert states == ["proposed", "superseded", "superseded"]
        assert len(calls) == 2 and "Include totals" in json.dumps(calls[-1][1])


async def test_restored_queued_decision_cannot_send_even_after_database_activation(tmp_path):
    write(tmp_path, document())
    settings = AppSettings(data_dir=tmp_path)
    sends = []

    async def unexpected(request):
        sends.append(request.url.host)
        return httpx2.Response(503)

    transport = httpx2.MockTransport(unexpected)
    app = create_app(settings, model_transport=transport)
    async with app.router.lifespan_context(app), open_local(app) as client:
        await enable_coordination(client)
        capacity = app.state.memory_extraction.model.capacity
        for _ in range(settings.limits.concurrent_model_requests):
            await capacity.acquire()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        identity = await accepted(client, epoch, "Check local totals", "before-restore")
        detail = await wait_plan(client, identity, "planning")
        job_id = detail["planning"]["job_id"]
    maintenance = DatabaseMaintenance(settings)
    backup = await asyncio.to_thread(maintenance.backup)
    restored = await asyncio.to_thread(maintenance.restore, backup)
    assert identity in restored.report.held_objective_ids
    await asyncio.to_thread(
        maintenance.activate, restored.report.restore_id, restored.review_digest
    )
    reopened = create_app(settings, model_transport=transport)
    async with reopened.router.lifespan_context(reopened), open_local(reopened) as client:
        current_epoch = (await client.get(ROOT)).json()["database_epoch"]
        assert current_epoch != epoch
        await wait_job(client, job_id, states=("succeeded", "cancelled", "recovery_required"))
        path = f"{ROOT}/objectives/{identity}"
        current = await client.get(path)
        assert current.json()["review_required"] and current.json()["planning"]["status"] == "held"
        resumed = await client.post(
            path + "/resume",
            headers={**key("restore-resume"), "If-Match": current.headers["etag"]},
            json={"database_epoch": current_epoch},
        )
        assert resumed.status_code == 409
        assert sends == []


async def test_model_change_during_pause_requires_the_original_source_route(tmp_path):
    async with planner(tmp_path) as (_, client, calls, _, release):
        release.set()
        state = (await client.get(ROOT)).json()
        epoch = {"database_epoch": state["database_epoch"]}
        identity = await accepted(client, epoch["database_epoch"], "Compare the reports", "create")
        await wait_plan(client, identity, "proposed")
        path = f"{ROOT}/objectives/{identity}"
        current = await client.get(path)
        paused = await client.post(
            path + "/pause",
            json=epoch,
            headers={**key("pause"), "If-Match": current.headers["etag"]},
        )
        assert paused.status_code == 202
        held = await client.post(
            path + "/inputs", json={**epoch, "text": "Include the totals"}, headers=key("held")
        )
        assert (await choose(client, state, "second/test-model", "switch")).status_code == 200
        resumed = await client.post(
            path + "/resume",
            json=epoch,
            headers={**key("resume"), "If-Match": held.headers["etag"]},
        )
        assert resumed.status_code == 202
        receipt = resumed.json()["planning"]
        assert (receipt["status"], receipt["reason"], receipt["job_id"]) == (
            "blocked",
            "required_source_route_denied",
            None,
        )
        assert len(calls) == 1
