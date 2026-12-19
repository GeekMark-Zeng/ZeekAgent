"""Work-item preferences take effect at native turn and tool boundaries."""

import asyncio

import pytest

from tests.api.test_hyperagent_adoptions import ordinary
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import document, write
from tests.integration.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_snapshot_continuation import answer


def models(root):
    config = document()
    profiles = config["providers"]["first"]["definition"]["model_profiles"]
    profiles[0].update(tool_calling=True, structured_output=True)
    profiles.append({**profiles[0], "name": "plain", "tool_calling": False})
    profiles.append(
        {
            **profiles[0],
            "name": "alternate",
            "reasoning": True,
            "reasoning_effort_levels": ["low", "high"],
            "reasoning_effort": "low",
        }
    )
    write(root, config)


async def open_task(
    app,
    client,
    project,
    permissions="workspace_full",
    *,
    instruction="Inspect the ledger",
    selection=None,
):
    await register(client, project)
    epoch = await allow_dispatch(client)
    accepted = await client.post(
        ROOT + "/objectives",
        json={
            "database_epoch": epoch,
            "text": f'{instruction} in "{project}".',
            "execution_settings": {"permission_level": permissions, **(selection or {})},
        },
        headers=key("ledger"),
    )
    goal = accepted.json()["objective_id"]
    item = await wait_task(app, client, goal, "dispatched")
    path = f"{ROOT}/tasks/{item['id']}"
    return epoch, path, (await client.get(path)).json()


async def edit(client, path, epoch, item, values, name):
    return await client.patch(
        path + "/execution-settings",
        json={
            "database_epoch": epoch,
            "control_epoch": item["control_epoch"],
            "expected_run_id": item.get("run_id"),
            "objective_control_epoch": item.get("objective_control_epoch", 1),
            **values,
        },
        headers={**key(name), "If-Match": f'"{item.get("settings_revision", 1)}"'},
    )


async def test_model_only_edit_inherits_the_selected_sessions_readonly_limit(tmp_path):
    plans = []
    config = document()
    profiles = config["providers"]["first"]["definition"]["model_profiles"]
    profiles.append(dict(profiles[0], name="alternate"))
    async with dispatch_service(tmp_path, plans, config=config) as (app, client, *_):
        space = await register(client, tmp_path / "arrivals")
        old = await ordinary(client, space, "Review yesterday's arrivals.")
        session = old["session_id"]
        plans.append({"outcome": "Inspect today's arrivals", "workspace_reference": session})
        epoch = await allow_dispatch(client)
        accepted = await client.post(
            ROOT + "/objectives",
            headers=key("today"),
            json={
                "database_epoch": epoch,
                "text": f"Start a new task in session {session}: inspect today's arrivals.",
                "execution_settings": {"permission_level": "workspace_full"},
            },
        )
        assert accepted.status_code == 202
        goal = accepted.json()["objective_id"]
        row = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{row['id']}"
        before = (await client.get(path)).json()
        run = await wait_status(client, before["run_id"], "succeeded")
        assert (
            before["permission_ceiling"]
            == run["execution_limit"]["permission_level"]
            == "workspace_readonly"
        )
        denied = await edit(
            client, path, epoch, before, {"permission_level": "workspace_full"}, "elevate"
        )
        assert denied.status_code == 403
        saved = await edit(
            client, path, epoch, before, {"model_ref": "first/alternate"}, "model-only"
        )
        assert saved.status_code == 200, saved.text
        receipt = saved.json()
        assert receipt["requested_settings"]["permission_level"] == "workspace_readonly"
        assert (
            receipt["permission_effect"] == "unchanged" and receipt["model_effect"] == "next_turn"
        )
        assert (await client.get(f"/api/v1/runs/{run['id']}")).json() == run
        assert (await client.get(path)).json()["requested_settings"][
            "model_ref"
        ] == "first/alternate"


async def test_automatic_task_routing_checks_the_source_before_sending_goal_history(
    tmp_path, monkeypatch
):
    project = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path, [{"workspace_reference": str(project), "outcome": "Inspect the ledger"}]
    ) as (app, client, *_):
        epoch, path, item = await open_task(app, client, project)
        await wait_status(client, item["run_id"], "succeeded")
        requests = []

        async def observe(schema, configuration, prompt, **kwargs):
            requests.append(configuration.model_binding.model_ref)
            from zeekagent.domain.developments import DevelopmentRouting

            return DevelopmentRouting(
                relation="continue",
                development_id=item["development_id"],
                confidence=1,
                reason="Same ledger",
            ), None

        monkeypatch.setattr(app.state.runs.development_router_model, "generate", observe)
        result = await client.post(
            f"/api/v1/sessions/{item['session_id']}/turns",
            headers=key("automatic"),
            json={
                "input": {
                    "content_blocks": [{"type": "text", "text": "Summarize the ledger again."}]
                },
                "model_ref": "second/test-model",
            },
        )
        assert result.status_code == 403, result.text
        assert result.json()["error"]["details"]["reason"] == "required_source_route_denied"
        assert requests == []
        assert (await client.get(path)).json()["run_id"] == item["run_id"]


async def test_restoring_an_authorized_level_does_not_revive_an_old_prepared_effect(tmp_path):
    from tests.api.test_operations import register as register_effect
    from zeekagent.domain.errors import ServiceError

    project = tmp_path / "project"
    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Write the ledger"}],
        hold_execution=True,
    ) as (app, client, release, invoked, _):
        epoch, path, item = await open_task(app, client, project, instruction="Write the ledger")
        try:
            await asyncio.wait_for(invoked.wait(), 8)
            run = await app.state.runs.get(item["run_id"])
            old = await register_effect(app, run, key="old-action")
            assert (
                await edit(
                    client, path, epoch, item, {"permission_level": "workspace_readonly"}, "narrow"
                )
            ).status_code == 200
            latest = (await client.get(path)).json()
            restored = await edit(
                client, path, epoch, latest, {"permission_level": "workspace_full"}, "restore-grant"
            )
            assert restored.status_code == 200, restored.text
            with pytest.raises(ServiceError) as error:
                await app.state.operations.record_start(old.id, old.version)
            assert error.value.details["reason"] == "work_item_permission_changed"
            assert (await app.state.operations.get(old.id)).status == "not_started"
            new = await register_effect(app, run, key="new-action")
            lease = await app.state.operations.record_start(new.id, new.version)
            assert (
                await app.state.operations.record_result(lease, "succeeded", None)
            ).status == "succeeded"
        finally:
            release.set()


async def test_model_and_permission_changes_follow_different_boundaries(tmp_path):
    project = tmp_path / "ledger"
    received = []

    async def reply(body):
        received.append(body)
        if len(received) == 1:
            return tool_stream([("ask_user", {"prompt": "Which row?"})])
        if len(received) == 2:
            return tool_stream([("write_file", {"path": "private.txt", "content": "unexpected"})])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Inspect ledger"}],
        main_reply=reply,
    ) as (app, client, *_):
        models(tmp_path)
        epoch, path, item = await open_task(app, client, project)
        run = await wait_status(client, item["run_id"], "waiting_input")
        session_url = "/api/v1/sessions/" + run["session_id"]
        session = (await client.get(session_url)).json()
        original = await app.state.runs.configuration(run["id"])
        unsupported = await edit(
            client, path, epoch, item, {"model_ref": "first/plain"}, "no-tools"
        )
        assert (
            unsupported.status_code == 422
            and unsupported.json()["error"]["details"]["capability"] == "tool_calling"
        )
        values = {
            "model_ref": "first/alternate",
            "reasoning_effort": "high",
            "permission_level": "workspace_readonly",
        }
        result = await edit(client, path, epoch, item, values, "change")
        assert result.status_code == 200, result.text
        assert (await edit(client, path, epoch, item, values, "change")).json() == result.json()
        assert (await edit(client, path, epoch, item, values, "stale")).status_code == 412
        current = (await client.get(path)).json()
        assert current["settings_revision"] == result.json()["settings_revision"] == 2
        assert current["current_model_ref"] == "first/test-model"
        assert current["requested_settings"]["model_ref"] == "first/alternate"
        assert current["run_permission"] == "workspace_readonly"
        assert await app.state.runs.configuration(run["id"]) == original
        (question,) = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
        await answer(client, run["id"], question, "The first row")
        completed = await wait_status(client, run["id"], "succeeded")
        assert completed["config_digest"] == run["config_digest"]
        assert all(c["model"] == "test-model" for c in received)
        assert "write_file" not in {t["function"]["name"] for t in received[1].get("tools", [])}
        assert not (project / "private.txt").exists()
        count = len(received)
        followup = await client.post(
            session_url + "/turns",
            json={
                "input": {"content_blocks": [{"type": "text", "text": "Summarize this ledger."}]},
                "development_action": "continue",
                "development_id": item["development_id"],
            },
            headers=key("followup"),
        )
        assert followup.status_code == 202, followup.text
        next_run = await wait_status(client, followup.json()["run_id"], "succeeded")
        assert next_run["execution_limit"]["permission_level"] == "workspace_readonly"
        assert next_run["execution_limit"]["work_item_id"] == item["id"]
        assert next_run["development_id"] == item["development_id"]
        assert (await client.get(path)).json()["run_id"] == next_run["id"]
        assert (
            received[count]["model"] == "alternate"
            and received[count]["reasoning_effort"] == "high"
        )
        live_session = (await client.get(session_url)).json()
        assert [live_session[k] for k in ("model_ref", "reasoning_effort", "permission_level")] == [
            session[k] for k in ("model_ref", "reasoning_effort", "permission_level")
        ]


async def test_late_approved_write_stays_blocked_after_the_user_regrants_the_level(
    tmp_path, monkeypatch
):
    from tests.api.test_hyperagent_detach_effects import set_permission
    from tests.api.test_session_starts import wait_job
    from tests.runtime.test_native_approvals import decide

    project = tmp_path / "project"
    external = tmp_path / "approval-test-note.txt"
    service_data = tmp_path / "core"
    service_data.mkdir()
    calls = []

    async def respond(body):
        calls.append(body["model"])
        return (
            tool_stream([("write_file", {"path": str(external), "content": "held"})])
            if len(calls) == 1
            else chat_stream()
        )

    async with dispatch_service(
        service_data,
        [{"workspace_reference": str(project), "outcome": "Write the note"}],
        hold_execution=True,
        main_reply=respond,
    ) as (app, client, release, invoked, _):
        epoch, path, item = await open_task(
            app, client, project, "full", instruction="Write the note"
        )
        await asyncio.wait_for(invoked.wait(), 8)
        await set_permission(client, "/api/v1/sessions/" + item["session_id"], "workspace_full")
        release.set()
        run = await wait_status(client, item["run_id"], "waiting_approval")
        (approval,) = (await client.get("/api/v1/approvals", params={"run_id": run["id"]})).json()[
            "items"
        ]
        reading, proceed = asyncio.Event(), asyncio.Event()
        original = app.state.connections.saver.aget_tuple

        async def slow(config):
            if (
                config["configurable"].get("checkpoint_id")
                == run["checkpoint_ref"]["checkpoint_id"]
            ):
                reading.set()
                await proceed.wait()
            return await original(config)

        monkeypatch.setattr(app.state.connections.saver, "aget_tuple", slow)
        try:
            recorded = await decide(client, approval, "approve")
            assert recorded.status_code == 200
            await asyncio.wait_for(reading.wait(), 5)
            assert (
                await edit(
                    client,
                    path,
                    epoch,
                    item,
                    {"permission_level": "workspace_readonly"},
                    "restrict",
                )
            ).status_code == 200
            latest = (await client.get(path)).json()
            restored = await edit(
                client, path, epoch, latest, {"permission_level": "full"}, "regrant"
            )
            assert restored.status_code == 200, restored.text
        finally:
            proceed.set()
        job = await wait_job(client, recorded.json()["approval"]["continuation_job_id"])
        assert job["status"] == "failed" and not external.exists() and len(calls) == 1


async def test_unrelated_development_does_not_inherit_managed_authority(tmp_path):
    project = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path, [{"workspace_reference": str(project), "outcome": "Inspect ledger"}]
    ) as (app, client, *_):
        epoch, path, item = await open_task(app, client, project, "workspace_readonly")
        await wait_status(client, item["run_id"], "succeeded")
        request = {
            "input": {"content_blocks": [{"type": "text", "text": "Review an independent topic."}]},
            "development_action": "new",
        }
        result = await client.post(
            f"/api/v1/sessions/{item['session_id']}/turns", json=request, headers=key("unrelated")
        )
        assert result.status_code == 202, result.text
        native = await wait_status(client, result.json()["run_id"], "succeeded")
        assert (
            native["development_id"] != item["development_id"] and "execution_limit" not in native
        )
        assert (await client.get(path)).json()["run_id"] == item["run_id"]


async def test_slow_model_validation_yields_to_a_newer_user_control(tmp_path, monkeypatch):
    from tests.api.test_hyperagent_task_controls import change
    from zeekagent.service.internal.application.hyper_execution_settings import (
        WorkItemSettingsService,
    )

    project = tmp_path / "project"
    async with dispatch_service(
        tmp_path, [{"workspace_reference": str(project), "outcome": "Inspect ledger"}]
    ) as (app, client, *_):
        models(tmp_path)
        epoch, path, item = await open_task(app, client, project)
        await wait_status(client, item["run_id"], "succeeded")
        entered, proceed = asyncio.Event(), asyncio.Event()
        original = WorkItemSettingsService.resolve

        async def slow(service, target, desired):
            result = await original(service, target, desired)
            entered.set()
            await proceed.wait()
            return result

        monkeypatch.setattr(WorkItemSettingsService, "resolve", slow)
        pending = asyncio.create_task(
            edit(client, path, epoch, item, {"model_ref": "first/alternate"}, "slow")
        )
        try:
            await asyncio.wait_for(entered.wait(), 5)
            paused = await asyncio.wait_for(
                change(client, path, "pause", epoch, "pause-during-edit"), 2
            )
            assert paused.status_code == 202, paused.text
        finally:
            proceed.set()
        rejected = await pending
        assert (
            rejected.status_code == 409
            and rejected.json()["error"]["details"]["reason"] == "work_item_control_changed"
        )
        current = (await client.get(path)).json()
        assert current["intent"] == "paused" and current["settings_revision"] == 1


async def test_edited_undispatched_work_keeps_its_configuration_when_the_plan_is_refreshed(
    tmp_path, monkeypatch
):
    from tests.api.test_hyperagent_planning import wait_plan

    project = tmp_path / "project"
    plan = [{"workspace_reference": str(project), "outcome": "Inspect the ledger"}]
    async with dispatch_service(tmp_path, plan) as (app, client, *_):
        models(tmp_path)
        await register(client, project)
        epoch = await allow_dispatch(client)
        started, proceed = asyncio.Event(), asyncio.Event()
        initial = app.state.session_starts.prepare_first

        async def slow(request):
            result = await initial(request)
            started.set()
            await proceed.wait()
            return result

        monkeypatch.setattr(app.state.session_starts, "prepare_first", slow)
        try:
            body = {
                "database_epoch": epoch,
                "text": f'Inspect "{project}".',
                "execution_settings": {"permission_level": "workspace_full"},
            }
            created = await client.post(ROOT + "/objectives", json=body, headers=key("new"))
            goal = created.json()["objective_id"]
            await asyncio.wait_for(started.wait(), 8)
            row = (await client.get(ROOT + "/tasks", params={"objective_id": goal})).json()[
                "items"
            ][0]
            path = f"{ROOT}/tasks/{row['id']}"
            item = (await client.get(path)).json()
            assert not item["run_id"]
            chosen = await edit(
                client,
                path,
                epoch,
                item,
                {"model_ref": "first/alternate", "permission_level": "workspace_readonly"},
                "before-first",
            )
            assert chosen.status_code == 200, chosen.text
            update = await client.post(
                f"{ROOT}/objectives/{goal}/inputs",
                json={**body, "text": f'Keep inspecting "{project}".'},
                headers=key("revision"),
            )
            assert update.status_code == 202, update.text
            await wait_plan(client, goal, "proposed")
            rows = (await client.get(ROOT + "/tasks", params={"objective_id": goal})).json()[
                "items"
            ]
            current = [r for r in rows if r["input_revision"] == 2]
            assert [r["id"] for r in current] == [item["id"]]
        finally:
            proceed.set()
        await wait_task(app, client, goal, "dispatched")
        task = (await client.get(path)).json()
        done = await wait_status(client, task["run_id"], "succeeded")
        assert done["execution_limit"]["permission_level"] == "workspace_readonly"
        assert task["current_model_ref"] == "first/alternate" and task["settings_revision"] == 2


@pytest.mark.parametrize("operation", ["retry", "replay"])
async def test_new_native_execution_uses_latest_preferences_and_retains_source_checkpoint(
    tmp_path, operation
):
    from tests.runtime.test_replays import create_replay
    from zeekagent.adapters.engines.langgraph.agent.api.checkpoints import CheckpointService
    from zeekagent.adapters.engines.langgraph.agent.api.replays import ReplayService

    project = tmp_path / "project"
    observed = []

    async def respond(body):
        observed.append(body["model"])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Inspect ledger"}],
        main_reply=respond,
    ) as (app, client, *_):
        models(tmp_path)
        epoch, path, item = await open_task(app, client, project)
        await wait_status(client, item["run_id"], "succeeded")
        old = await app.state.runs.get(item["run_id"])
        result = await edit(
            client,
            path,
            epoch,
            item,
            {"model_ref": "first/alternate", "reasoning_effort": "high"},
            "model",
        )
        assert result.status_code == 200, result.text
        if operation == "retry":
            request = await client.post(
                f"/api/v1/turns/{old.turn_id}/runs",
                json={"retry_of_run_id": old.id},
                headers=key("retry"),
            )
            assert request.status_code == 202, request.text
            new = request.json()["run_id"]
        else:
            checkpoints = CheckpointService(
                app.state.connections.business, app.state.connections.saver
            )
            point = next(
                p
                for p in (await checkpoints.page(old.session_id, limit=100)).items
                if p.superstep == 0
            )
            service = ReplayService(app.state.runs, checkpoints, app.state.working_copies)
            new = (await create_replay(service, old, point)).id
        completed = await wait_status(client, new, "succeeded")
        assert (
            observed[-1] == "alternate"
            and completed["execution_limit"]["work_item_id"] == item["id"]
        )
        assert (await client.get(path)).json()["current_reasoning_effort"] == "high"
        assert (await app.state.runs.get(old.id)).checkpoint_ref == old.checkpoint_ref


@pytest.mark.parametrize("later", ["replace-once", "later-stop", "new-source"])
async def test_immediate_change_settles_the_original_before_one_native_replacement(
    tmp_path, monkeypatch, later
):
    from tests.api.test_hyperagent_task_controls import change
    from tests.runtime.test_file_mutations import effect_rows

    project = tmp_path / "ledger"
    entered, finish = asyncio.Event(), asyncio.Event()
    observed = []

    async def respond(body):
        observed.append(body["model"])
        if len(observed) == 1:
            return tool_stream(
                [("write_file", {"path": "saved.txt", "content": "completed effect"})]
            )
        if len(observed) == 2:
            entered.set()
            await finish.wait()
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Write the ledger"}],
        main_reply=respond,
    ) as (app, client, *_):
        models(tmp_path)
        epoch, path, item = await open_task(app, client, project, instruction="Write the ledger")
        boundary, proceed = asyncio.Event(), asyncio.Event()
        try:
            await asyncio.wait_for(entered.wait(), 8)
            old = item["run_id"]
            before = await effect_rows(app.state.runs, old)
            assert len(before) == 1 and before[0]["status"] == "succeeded"
            original = app.state.runs.prepare_configuration

            async def hold_replacement(session, request):
                configuration = await original(session, request)
                if configuration.model_ref == "first/alternate":
                    boundary.set()
                    await proceed.wait()
                return configuration

            monkeypatch.setattr(app.state.runs, "prepare_configuration", hold_replacement)
            values = {"model_ref": "first/alternate", "apply_mode": "stop_then_restart"}
            edited = await edit(client, path, epoch, item, values, "change-now")
            assert (
                edited.status_code == 200 and edited.json()["model_effect"] == "pending_restart"
            ), edited.text
            assert (
                await edit(client, path, epoch, item, values, "change-now")
            ).json() == edited.json()
            await asyncio.wait_for(boundary.wait(), 8)
            assert (await client.get("/api/v1/runs/" + old)).json()["status"] == "cancelled"
            assert (await client.get(path)).json()["run_id"] == old
            preparing = app.state.dispatcher.managed.preparing
            if later == "later-stop":
                stopped = await change(client, path, "stop", epoch, "user-stop")
                assert stopped.status_code == 202, stopped.text
            if later == "new-source":
                changed = await client.post(
                    f"{ROOT}/objectives/{item['objective_id']}/inputs",
                    headers=key("new-source"),
                    json={
                        "database_epoch": epoch,
                        "text": "Review the overall requirements again.",
                    },
                )
                assert changed.status_code == 202, changed.text
                assert (await client.get(path)).json()["model_change_status"] == "held"
        finally:
            finish.set()
            proceed.set()
        if later != "replace-once":
            await asyncio.wait_for(asyncio.shield(preparing), 5)
            assert (await client.get(path)).json()["run_id"] == old
            if later == "later-stop":
                assert observed == ["test-model", "test-model"]
        else:
            async with asyncio.timeout(10):
                while True:
                    signal = app.state.connections.business.events_committed
                    current = (await client.get(path)).json()
                    if current["run_id"] != old:
                        break
                    await signal.wait()
            new = await wait_status(client, current["run_id"], "succeeded")
            assert (new["session_id"], new["development_id"]) == (
                item["session_id"],
                item["development_id"],
            )
            assert (
                new["execution_limit"]["work_item_id"] == item["id"] and observed[-1] == "alternate"
            )
            assert not await effect_rows(app.state.runs, new["id"])
        assert await effect_rows(app.state.runs, old) == before
        assert (project / "saved.txt").read_text(encoding="utf-8") == "completed effect"


@pytest.mark.parametrize("effort", [None, "high"], ids=["default-effort", "explicit-effort"])
async def test_equivalent_provider_reference_does_not_stop_the_running_model(tmp_path, effort):
    project = tmp_path / "project"
    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Inspect ledger"}],
        hold_execution=True,
    ) as (app, client, release, invoked, _):
        models(tmp_path)
        selection = {"model_ref": "first/alternate", "reasoning_effort": effort} if effort else {}
        epoch, path, item = await open_task(app, client, project, selection=selection)
        try:
            await asyncio.wait_for(invoked.wait(), 8)
            original = await app.state.runs.configuration(item["run_id"])
            model = original.model_binding
            stable = model.provider_resource_id + "/" + model.profile.name
            assert stable != original.model_ref
            result = await edit(
                client,
                path,
                epoch,
                item,
                {"model_ref": stable, "apply_mode": "stop_then_restart"},
                "same-model",
            )
            assert result.status_code == 200 and result.json()["model_effect"] == "next_turn", (
                result.text
            )
            assert result.json()["requested_settings"]["reasoning_effort"] == effort
            current = (await client.get(path)).json()
            assert current["run_id"] == item["run_id"] and current["activity"] == "running"
        finally:
            release.set()


async def test_invalid_model_scope_effort_and_permission_leave_current_run_untouched(tmp_path):
    project = tmp_path / "project"
    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Inspect ledger"}],
        hold_execution=True,
    ) as (app, client, release, invoked, _):
        models(tmp_path)
        epoch, path, item = await open_task(app, client, project, "workspace_readonly")
        try:
            await asyncio.wait_for(invoked.wait(), 8)
            for values, status, reason in [
                (
                    {
                        "model_ref": "first/alternate",
                        "apply_mode": "stop_then_restart",
                        "expected_run_id": "old-run",
                    },
                    409,
                    "execution_scope_changed",
                ),
                (
                    {"model_ref": "second/test-model", "apply_mode": "stop_then_restart"},
                    403,
                    "required_source_route_denied",
                ),
                ({"model_ref": "first/alternate", "reasoning_effort": "medium"}, 422, None),
                ({"permission_level": "full"}, 403, "mandate_permission_required"),
            ]:
                response = await edit(client, path, epoch, item, values, str(status) + str(reason))
                assert response.status_code == status, response.text
                if reason:
                    assert response.json()["error"]["details"]["reason"] == reason
            current = (await client.get(path)).json()
            assert current["settings_revision"] == 1 and current["run_id"] == item["run_id"]
            assert (
                current["run_permission"] == "workspace_readonly"
                and current["activity"] == "running"
            )
        finally:
            release.set()


async def test_unsettled_effect_blocks_model_replacement_until_native_reconciliation(tmp_path):
    from tests.api.test_operations import evidence, unknown

    project = tmp_path / "project"
    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Inspect ledger"}],
        hold_execution=True,
    ) as (app, client, release, invoked, _):
        models(tmp_path)
        epoch, path, item = await open_task(app, client, project)
        await asyncio.wait_for(invoked.wait(), 8)
        run = await app.state.runs.get(item["run_id"])
        operation = await unknown(app, run)
        accepted = await edit(
            client,
            path,
            epoch,
            item,
            {"model_ref": "first/alternate", "apply_mode": "stop_then_restart"},
            "switch",
        )
        assert accepted.status_code == 200, accepted.text
        release.set()
        from tests.api.test_hyperagent_task_controls import wait_activity

        state = await wait_activity(app, client, path, "review_required")
        assert state["model_change_status"] == "pending" and state["activity"] == "review_required"
        assert state["run_id"] == run.id
    async with dispatch_service(
        tmp_path, [{"workspace_reference": str(project), "outcome": "Inspect ledger"}]
    ) as (app, client, *_):
        models(tmp_path)
        restored = (await client.get(path)).json()
        assert restored["run_id"] == run.id and restored["model_change_status"] == "pending"
        artifact = await evidence(client)
        decision = await client.post(
            f"/api/v1/operations/{operation.id}/resolutions",
            headers={"If-Match": f'"{operation.version}"', **key("resolve")},
            json={
                "expected_version": operation.version,
                "action_digest": operation.action_digest,
                "outcome": "confirmed_not_executed",
                "evidence_artifact_ids": [artifact["id"]],
                "note": "Inspected the target.",
            },
        )
        assert decision.status_code == 200, decision.text
        async with asyncio.timeout(9):
            while True:
                signal = app.state.connections.business.events_committed
                latest = (await client.get(path)).json()
                if latest["run_id"] != run.id:
                    break
                await signal.wait()
        fresh = await wait_status(client, latest["run_id"], "succeeded")
        assert (
            fresh["development_id"] == run.development_id and fresh["session_id"] == run.session_id
        )


async def test_queued_run_keeps_model_until_user_applies_the_pending_model_now(
    tmp_path, monkeypatch
):
    project = tmp_path / "project"
    async with dispatch_service(
        tmp_path, [{"workspace_reference": str(project), "outcome": "Inspect ledger"}]
    ) as (app, client, *_):
        models(tmp_path)

        async def park(*args, **kwargs):
            return None

        with monkeypatch.context() as gated:
            gated.setattr(app.state.runs, "claim", park)
            epoch, path, item = await open_task(app, client, project)
            before = (await client.get("/api/v1/runs/" + item["run_id"])).json()
            assert before["status"] == "queued"
            staged = await edit(
                client, path, epoch, item, {"model_ref": "first/alternate"}, "stage"
            )
            assert staged.status_code == 200 and staged.json()["model_effect"] == "next_turn"
            latest = (await client.get(path)).json()
            assert latest["current_model_ref"] == "first/test-model"
            assert (await client.get("/api/v1/runs/" + before["id"])).json()["status"] == "queued"
            immediate = await edit(
                client,
                path,
                epoch,
                latest,
                {"model_ref": "first/alternate", "apply_mode": "stop_then_restart"},
                "apply-now",
            )
            assert (
                immediate.status_code == 200
                and immediate.json()["model_effect"] == "pending_restart"
            ), immediate.text
        app.state.dispatcher.notify()
        async with asyncio.timeout(10):
            while True:
                signal = app.state.connections.business.events_committed
                current = (await client.get(path)).json()
                if current["run_id"] != before["id"]:
                    break
                await signal.wait()
        await wait_status(client, current["run_id"], "succeeded")
        assert (await client.get("/api/v1/runs/" + before["id"])).json()["config_digest"] == before[
            "config_digest"
        ]
