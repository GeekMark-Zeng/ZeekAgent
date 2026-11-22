"""User-owned coordination preferences keep their origin, route and revision across objectives."""

import asyncio
import json

import pytest

from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, choose, planner, wait_plan


async def remember(client, epoch, preference, request_key):
    body = {"database_epoch": epoch, "text": "Remember for future coordination: " + preference}
    response = await client.post(ROOT + "/objectives", json=body, headers=key(request_key))
    assert response.status_code == 202, response.text
    replay = await client.post(ROOT + "/objectives", json=body, headers=key(request_key))
    assert replay.json() == response.json()
    page = await client.get(ROOT + "/memories")
    assert page.status_code == 200, page.text
    return response.json(), next(
        row for row in page.json()["items"] if row["content"] == preference
    )


async def disable_retrieval(client):
    settings = await client.get("/api/v1/service/settings")
    saved = await client.patch(
        "/api/v1/service/settings",
        headers={**key("no-recall"), "If-Match": settings.headers["etag"]},
        json={"memory": {**settings.json()["memory"], "retrieval_enabled": False}},
    )
    assert saved.status_code == 200, saved.text


async def test_correction_cannot_send_new_text_to_a_coordinator_outside_its_current_binding(
    tmp_path,
):
    async with planner(tmp_path) as (_, client, calls, _, release):
        state = (await client.get(ROOT)).json()
        epoch = state["database_epoch"]
        _, memory = await remember(client, epoch, "List the manifest owner.", "original")
        assert (await choose(client, state, "second/test-model", "second")).status_code == 200
        update = "Add the private manifest signatory DOCK_215."
        revised = await client.post(
            f"{ROOT}/memories/{memory['id']}/revise",
            json={"database_epoch": epoch, "content": update},
            headers={**key("correct"), "If-Match": '"1"'},
        )
        assert revised.status_code == 200, revised.text
        latest = (await client.get(ROOT)).json()
        assert (await choose(client, latest, "first/test-model", "first")).status_code == 200
        release.set()
        goal = await accepted(client, epoch, "Review the manifest.", "lookup")
        await wait_plan(client, goal, "proposed")
        assert calls and "DOCK_215" not in str(calls[-1][1]["messages"])
        local = await client.get(f"{ROOT}/memories/{revised.json()['id']}")
        assert local.json()["content"] == update


async def test_correcting_an_explicit_preference_fences_the_actual_inflight_plan(tmp_path):
    async with planner(tmp_path) as (_, client, calls, entered, release):
        state = (await client.get(ROOT)).json()
        epoch = state["database_epoch"]
        selected = await choose(client, state, "first/test-model", "pin-first")
        assert selected.status_code == 200
        policy_revision = selected.json()["config_revision"]
        assert policy_revision > 1
        original = "Include the dock owner in cargo handoff reports."
        saved, memory = await remember(client, epoch, original, "original")
        assert not calls
        assert memory["basis"]["input_id"] == saved["input_id"]
        assert memory["basis"]["objective_id"] == saved["objective_id"]
        assert memory["basis"]["strength"] == "user_statement"
        assert memory["scope"] == "user" and memory["version"] == 1
        identity = memory["id"]
        assert (await client.get("/api/v1/memories/" + identity)).status_code == 404
        assert not (await client.get("/api/v1/memories")).json()["items"]
        assert not (
            await client.post(
                "/api/v1/memory-search", json={"scope": "user", "mode": "keyword", "query": "cargo"}
            )
        ).json()["items"]
        target = await accepted(client, epoch, "Prepare the cargo handoff report.", "target")
        try:
            await asyncio.wait_for(entered.wait(), 8)
            assert original in json.dumps(calls[0][1]["messages"])
            base = f"{ROOT}/objectives/{target}/context"
            (decision,) = (await client.get(base)).json()["items"]
            refs = f"{base}/{decision['id']}/sources"
            source = next(
                row for row in (await client.get(refs)).json()["items"] if row["kind"] == "memory"
            )
            assert (
                source["resource_id"] == identity and source["version"] == 1 and source["included"]
            )
            assert source["policy_revision"] == policy_revision
            new = "Identify the receiving team in cargo handoff reports."
            revise = f"{ROOT}/memories/{identity}/revise"
            headers = {**key("correction"), "If-Match": '"1"'}
            body = {"database_epoch": epoch, "content": new}
            changed = await client.post(revise, json=body, headers=headers)
            assert changed.status_code == 200, changed.text
            replacement = changed.json()
            assert changed.headers["etag"] == f'"{replacement["version"]}"'
            assert replacement["supersedes"] == identity
            revised = await client.get(f"{ROOT}/memories/{replacement['id']}")
            assert revised.headers["etag"] == changed.headers["etag"]
            assert (
                revised.json()["content"] == new
                and revised.json()["basis"]["strength"] == "user_correction"
            )
            assert (await client.post(revise, json=body, headers=headers)).json() == replacement
            assert (
                await client.post(revise, json=body, headers={**headers, **key("late")})
            ).status_code == 412
        finally:
            release.set()
        current = await wait_plan(client, target, "proposed")
        assert current["planning"]["job_id"] != decision["job_id"]
        previous = (await client.get(f"/api/v1/jobs/{decision['job_id']}")).json()
        assert previous["result"]["reason"] == "coordination_memory_changed"
        assert (
            len(calls) == 2
            and new in str(calls[-1][1]["messages"])
            and original not in str(calls[-1][1]["messages"])
        )
        source = next(
            row for row in (await client.get(refs)).json()["items"] if row["kind"] == "memory"
        )
        assert not source["available"]
        second = await accepted(client, epoch, "Review the cargo handoff.", "again")
        await wait_plan(client, second, "proposed")
        prompt = json.dumps(calls[-1][1]["messages"])
        assert new in prompt and original not in prompt


async def test_recall_honors_the_original_route_and_forgetting_survives_restart(tmp_path):
    preference = "Use the private cargo marker CRANE_417 in handoff reports."
    async with planner(tmp_path) as (_, client, calls, _, release):
        initial = (await client.get(ROOT)).json()
        epoch = initial["database_epoch"]
        _, memory = await remember(client, epoch, preference, "remember")
        assert not calls
        switched = await choose(client, initial, "second/test-model", "switch")
        assert switched.status_code == 200
        release.set()
        goal = await accepted(client, epoch, "Review cargo handoff reports.", "foreign-route")
        await wait_plan(client, goal, "proposed")
        assert calls[-1][0] == "second.example.test" and "CRANE_417" not in str(calls[-1][1])
        delete = f"{ROOT}/memories/{memory['id']}/forget"
        headers = {**key("forget"), "If-Match": '"1"'}
        assert (
            await client.post(delete, json={"database_epoch": epoch}, headers=headers)
        ).status_code == 200
        assert (
            await client.post(delete, json={"database_epoch": epoch}, headers=headers)
        ).status_code == 200
    async with planner(tmp_path) as (_, client, calls, _, release):
        assert not (await client.get(ROOT + "/memories")).json()["items"]
        assert (await client.get(f"{ROOT}/memories/{memory['id']}")).status_code == 404
        state = (await client.get(ROOT)).json()
        assert (await choose(client, state, None, "original-route")).status_code == 200
        release.set()
        goal = await accepted(
            client, epoch, "Prepare another cargo handoff report.", "after-restart"
        )
        await wait_plan(client, goal, "proposed")
        assert "CRANE_417" not in str(calls)


async def test_an_existing_user_retrieval_setting_applies_to_new_coordination_requests(tmp_path):
    preference = "Use DOCK_278 in cargo reports."
    async with planner(tmp_path) as (_, client, calls, _, release):
        state = (await client.get(ROOT)).json()
        epoch = state["database_epoch"]
        await remember(client, epoch, preference, "remember")
        await disable_retrieval(client)
        release.set()
        goal = await accepted(client, epoch, "Prepare a cargo report.", "cargo")
        await wait_plan(client, goal, "proposed")
        assert "DOCK_278" not in str(calls[-1][1]["messages"])
        assert (await client.get(ROOT + "/memories")).json()["items"][0]["content"] == preference


async def test_disabling_recall_before_plan_commit_rebuilds_without_the_preference(
    tmp_path, monkeypatch
):
    ready, proceed = asyncio.Event(), asyncio.Event()
    async with planner(tmp_path) as (app, client, calls, _, release):
        finish = app.state.jobs.finish

        async def finish_after_setting_change(lease, status, **kwargs):
            if (
                lease.job.kind == "hyper_coordination"
                and status == "succeeded"
                and not ready.is_set()
            ):
                ready.set()
                await proceed.wait()
            return await finish(lease, status, **kwargs)

        monkeypatch.setattr(app.state.jobs, "finish", finish_after_setting_change)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        preference = "Use DOCK_457 in cargo reports."
        await remember(client, epoch, preference, "remember")
        release.set()
        goal = await accepted(client, epoch, "Prepare the cargo report.", "cargo")
        try:
            await asyncio.wait_for(ready.wait(), 8)
            assert preference in str(calls[0][1]["messages"])
            stale_job = (await client.get(f"{ROOT}/objectives/{goal}")).json()["planning"]["job_id"]
            await disable_retrieval(client)
        finally:
            proceed.set()
        detail = await wait_plan(client, goal, "proposed")
        assert detail["planning"]["job_id"] != stale_job
        discarded = (await client.get(f"/api/v1/jobs/{stale_job}")).json()["result"]
        assert discarded["reason"] == "coordination_memory_changed" and discarded["plan"] is None
        assert len(calls) == 2 and preference not in str(calls[1][1]["messages"])


async def test_interrupted_store_write_is_recovered_once_from_the_original_user_input(
    tmp_path, monkeypatch
):
    preference = "Report cargo exceptions by dock."
    body = {"text": "/remember " + preference}
    async with planner(tmp_path) as (app, client, calls, _, _):
        body["database_epoch"] = (await client.get(ROOT)).json()["database_epoch"]

        async def offline(*args, **kwargs):
            raise OSError("Test Store unavailable")

        monkeypatch.setattr(app.state.connections.store, "aput", offline)
        pending = await client.post(ROOT + "/objectives", headers=key("durable"), json=body)
        assert pending.status_code == 503 and pending.json()["error"]["retryable"]
        assert not calls
    async with planner(tmp_path) as (_, client, calls, _, _):
        replay = await client.post(ROOT + "/objectives", headers=key("durable"), json=body)
        assert replay.status_code == 202, replay.text
        (memory,) = (await client.get(ROOT + "/memories")).json()["items"]
        assert (
            memory["content"] == preference
            and memory["basis"]["input_id"] == replay.json()["input_id"]
        )
        assert not calls


@pytest.mark.parametrize(
    "message",
    [
        "For this delivery only, use temporary dock 35.",
        "Inspect this example:\n```text\n/remember private dock 42\n```",
    ],
)
async def test_temporary_requirements_and_quoted_examples_never_become_user_preferences(
    tmp_path, message
):
    async with planner(tmp_path) as (_, client, calls, _, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        release.set()
        goal = await accepted(client, epoch, message, "ordinary")
        await wait_plan(client, goal, "proposed")
        assert len(calls) == 1 and not (await client.get(ROOT + "/memories")).json()["items"]


async def test_forgetting_one_instruction_preserves_an_identical_preference_from_another_source(
    tmp_path,
):
    async with planner(tmp_path) as (_, client, calls, _, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        content = "Name the dock owner for cargo reports."
        first, _ = await remember(client, epoch, content, "one")
        second, _ = await remember(client, epoch, content, "two")
        memories = (await client.get(ROOT + "/memories")).json()["items"]
        assert len(memories) == 2
        ids = {m["basis"]["input_id"]: m["id"] for m in memories}
        assert ids[first["input_id"]] != ids[second["input_id"]]
        removed = await client.post(
            f"{ROOT}/memories/{ids[first['input_id']]}/forget",
            json={"database_epoch": epoch},
            headers={**key("forget-one"), "If-Match": '"1"'},
        )
        assert removed.status_code == 200
        remaining = await client.get(ROOT + "/memories")
        assert remaining.status_code == 200, remaining.text
        assert [m["id"] for m in remaining.json()["items"]] == [ids[second["input_id"]]]
        release.set()
        goal = await accepted(client, epoch, "Prepare the cargo reports.", "current")
        await wait_plan(client, goal, "proposed")
        assert content in str(calls[-1][1])


async def test_common_function_words_do_not_carry_private_preferences_between_unrelated_goals(
    tmp_path,
):
    async with planner(tmp_path) as (_, client, calls, _, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        await remember(
            client, epoch, "Include the cargo identifier DOCK_146 in manifests.", "cargo"
        )
        release.set()
        goal = await accepted(client, epoch, "Explain the rainfall chart.", "weather")
        await wait_plan(client, goal, "proposed")
        assert "DOCK_146" not in str(calls[-1][1])
        base = f"{ROOT}/objectives/{goal}/context"
        (receipt,) = (await client.get(base)).json()["items"]
        assert receipt["source_count"] == 1


@pytest.mark.parametrize("change", ["during_request", "after_receipt", "disable_before_publish"])
async def test_withdrawn_preference_restarts_only_the_report_analysis(
    tmp_path, monkeypatch, change
):
    from tests.api.test_hyperagent_directed_inputs import send, source_record
    from tests.api.test_hyperagent_dispatch import (
        allow_dispatch,
        dispatch_service,
        register,
        wait_status,
    )
    from tests.api.test_hyperagent_receiver_instructions import dispatched
    from tests.integrations.test_models import chat_stream
    from tests.runtime.test_file_tools import tool_stream
    from tests.runtime.test_intent_pipeline import json_stream

    project = tmp_path / "manifest"
    reports = []
    native = []
    started, release = asyncio.Event(), asyncio.Event()
    private = "Use the cargo manifest code DOCK_029 in coordination summaries."

    async def respond(body):
        prompt = str(body["messages"])
        if "Analyze the workspace reports" in prompt:
            reports.append(prompt)
            if change == "during_request" and len(reports) == 1:
                started.set()
                await release.wait()
            return json_stream(
                {
                    "summary": "Old advice" if private in prompt else "Verified manifest",
                    "next_steps": [],
                    "source_numbers": [1],
                }
            )
        native.append(prompt)
        if len(native) == 1:
            return tool_stream(
                [("report_to_coordinator", {"kind": "result", "summary": "Manifest is complete."})]
            )
        return chat_stream()

    plan = [{"outcome": "Review the cargo manifest", "workspace_reference": str(project)}]
    async with dispatch_service(tmp_path, plan, main_reply=respond) as (app, client, *_):
        await register(client, project)
        epoch = await allow_dispatch(client)
        _, memory = await remember(client, epoch, private, "future")
        goal = await accepted(client, epoch, f'Review the cargo manifest in "{project}".', "goal")
        (work,) = await dispatched(client, goal, 1)
        await wait_status(client, work["run_id"], "succeeded")
        if change == "after_receipt":
            from zeekagent.modules.storage.internal.persistence.hyperagent import context_journal

            record = context_journal.record_context

            async def hold_review_receipt(*args, **kwargs):
                await record(*args, **kwargs)
                if not started.is_set():
                    started.set()
                    await release.wait()

            monkeypatch.setattr(context_journal, "record_context", hold_review_receipt)
        elif change == "disable_before_publish":
            finish = app.state.jobs.finish

            async def hold_review_publication(lease, status, **kwargs):
                if (
                    lease.job.kind == "hyper_review"
                    and status == "succeeded"
                    and not started.is_set()
                ):
                    started.set()
                    await release.wait()
                return await finish(lease, status, **kwargs)

            monkeypatch.setattr(app.state.jobs, "finish", hold_review_publication)
        result = await send(client, goal, epoch, "/review What needs attention?", "review")
        try:
            await asyncio.wait_for(started.wait(), 8)
            if change == "after_receipt":
                assert reports == []
            else:
                assert private in reports[0]
            if change == "disable_before_publish":
                await disable_retrieval(client)
            else:
                forgotten = await client.post(
                    f"{ROOT}/memories/{memory['id']}/forget",
                    json={"database_epoch": epoch},
                    headers={**key("forget"), "If-Match": '"1"'},
                )
                assert forgotten.status_code == 200
        finally:
            release.set()
        async with asyncio.timeout(8):
            while True:
                committed = app.state.connections.business.events_committed
                answer = (await source_record(client, goal, result))["inquiry"]
                if answer["status"] not in ("queued", "running"):
                    break
                await committed.wait()
        assert (
            answer["status"] == "answered" and answer["analysis"]["summary"] == "Verified manifest"
        )
        assert len(reports) == (1 if change == "after_receipt" else 2)
        assert private not in reports[-1]
        assert all("DOCK_029" not in prompt for prompt in native)
        assert (await client.get(f"{ROOT}/tasks/{work['id']}")).json()["run_id"] == work["run_id"]


async def test_restoring_a_backup_keeps_preferences_local_until_their_authority_is_renewed(
    tmp_path,
):
    from zeekagent.config import AppSettings
    from zeekagent.modules.service.internal.application.database_maintenance import (
        DatabaseMaintenance,
    )

    async with planner(tmp_path) as (_, client, _, _, _):
        old = (await client.get(ROOT)).json()["database_epoch"]
        _, memory = await remember(client, old, "Retain cargo marker DOCK_035.", "remember")
    maintenance = DatabaseMaintenance(AppSettings(data_dir=tmp_path))
    backup = await asyncio.to_thread(maintenance.backup)
    envelope = await asyncio.to_thread(maintenance.restore, backup)
    await asyncio.to_thread(
        maintenance.activate, envelope.report.restore_id, envelope.review_digest
    )
    async with planner(tmp_path) as (_, client, calls, _, release):
        new = (await client.get(ROOT)).json()["database_epoch"]
        assert new != old
        route = f"{ROOT}/memories/{memory['id']}"
        assert (await client.get(route)).json()["source_available"] is False
        revise = await client.post(
            route + "/revise",
            json={"database_epoch": new, "content": "Carry the cargo marker."},
            headers={**key("review"), "If-Match": '"1"'},
        )
        assert revise.status_code == 409
        release.set()
        goal = await accepted(client, new, "Read the cargo marker.", "fresh")
        await wait_plan(client, goal, "proposed")
        assert "DOCK_035" not in str(calls)
        headers = {**key("forget"), "If-Match": '"1"'}
        assert (
            await client.post(route + "/forget", json={"database_epoch": old}, headers=headers)
        ).status_code == 409
        assert (
            await client.post(route + "/forget", json={"database_epoch": new}, headers=headers)
        ).status_code == 200


@pytest.mark.parametrize("fault", ["store", "search"])
async def test_unavailable_preferences_preserve_dispatch_to_an_explicit_workspace(tmp_path, fault):
    from tests.api.test_hyperagent_dispatch import (
        allow_dispatch,
        dispatch_service,
        register,
        wait_status,
    )
    from tests.api.test_hyperagent_receiver_instructions import dispatched

    project = tmp_path / "manifest"
    plan = [{"outcome": "Read the cargo manifest", "workspace_reference": str(project)}]
    async with dispatch_service(tmp_path, plan) as (app, client, *_):
        workspace = await register(client, project)
        epoch = await allow_dispatch(client)
        _, missing = await remember(
            client, epoch, "Use PRIVATE_DOCK_316 in cargo reports.", "coordination"
        )
        if fault == "store":
            await app.state.connections.store.adelete(
                ("users", missing["scope_id"], "coordination"), missing["id"]
            )
            view = await client.get(ROOT + "/memories")
            assert view.status_code == 503 and "PRIVATE_DOCK_316" not in view.text
        else:
            from sqlalchemy import event
            from sqlalchemy.exc import OperationalError

            def offline(conn, cursor, statement, parameters, context, executemany):
                if "bm25(zeek_memory_search)" in statement:
                    raise OperationalError(
                        statement, parameters, OSError("Test keyword index unavailable")
                    )

            event.listen(
                app.state.connections.business.engine.sync_engine, "before_cursor_execute", offline
            )
        goal = await accepted(
            client, epoch, f'Read the cargo manifest in "{project}".', "exact-workspace"
        )
        (work,) = await dispatched(client, goal, 1)
        assert work["workspace_id"] == workspace["id"]
        await wait_status(client, work["run_id"], "succeeded")
        base = f"{ROOT}/objectives/{goal}/context"
        (decision,) = (await client.get(base)).json()["items"]
        sources = (await client.get(f"{base}/{decision['id']}/sources")).json()["items"]
        assert [source["kind"] for source in sources] == ["user_input"]


async def test_concurrent_corrections_replace_the_same_preference_only_once(tmp_path):
    async with planner(tmp_path) as (_, client, calls, _, _):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        _, original = await remember(client, epoch, "List cargo owners.", "remember")
        url = f"{ROOT}/memories/{original['id']}/revise"
        choices = ["List cargo reviewers.", "List cargo receivers."]

        async def revise(i):
            return await client.post(
                url,
                json={"database_epoch": epoch, "content": choices[i]},
                headers={**key("revise-" + str(i)), "If-Match": '"1"'},
            )

        results = await asyncio.gather(revise(0), revise(1))
        assert sorted(item.status_code for item in results) == [200, 412]
        winner = next(i for i, item in enumerate(results) if item.status_code == 200)
        assert (await revise(winner)).json() == results[winner].json()
        visible = (await client.get(ROOT + "/memories")).json()["items"]
        assert [(m["content"], m["supersedes"]) for m in visible if m["status"] == "active"] == [
            (choices[winner], original["id"])
        ]
        assert len(visible) == 2 and not calls
