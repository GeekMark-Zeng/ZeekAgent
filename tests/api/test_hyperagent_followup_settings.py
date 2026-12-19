"""An addressed coordination message can change one existing execution's preferences."""

import asyncio

import pytest

from tests.api.test_hyperagent_directed_inputs import native_inputs, send, source_record
from tests.api.test_hyperagent_dispatch import dispatch_service, wait_status
from tests.api.test_hyperagent_execution_settings import models, open_task
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.integration.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_snapshot_continuation import answer
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import schema_name
from tests.runtime.test_workflow_delivery import workflow_view


def answer_empty_workspace(body, stages):
    """Account for every call after assignment, including a real structured refusal."""
    if schema_name(body) == "VerificationReport":
        stages.append(("verification", body["model"]))
        blocked = report("blocked")
        blocked.update(summary="No local receipt is available to inspect.", dependency_paths=[])
        return json_stream(blocked)
    stage = workflow_view(body)
    if stage["stage"] == "implementation":
        return None
    stages.append((stage["stage"], body["model"]))
    if stage["stage"] == "delivery":
        assert stage["verification_status"] == "incomplete"
    return chat_stream()


EMPTY_REVIEW = [("verification", "alternate"), ("repair", "alternate"), ("delivery", "alternate")]


async def test_one_message_changes_two_existing_recipients_and_only_delivers_actual_work(tmp_path):
    from tests.api.test_hyperagent_addressed_settings import claims, configured
    from tests.api.test_hyperagent_dispatch import accepted, allow_dispatch, register
    from tests.api.test_hyperagent_receiver_instructions import dispatched

    proposals, assignments = [], []
    async with dispatch_service(
        tmp_path, proposals, config=configured(), source_assignments=assignments
    ) as (app, client, *_):
        spaces = [
            await register(client, tmp_path / name / "ledger", name) for name in ("North", "South")
        ]
        lines = [
            f"For {space['id']}: review the {label} ledger."
            for space, label in zip(spaces, ("North", "South"), strict=True)
        ]
        proposals.extend(
            {"workspace_reference": space["id"], "outcome": label}
            for space, label in zip(spaces, ("North", "South"), strict=True)
        )
        assignments.extend(claims(lines))
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join(lines), "start-pair")
        left, right = sorted(await dispatched(client, goal, 2), key=lambda row: row["outcome"])
        for item in (left, right):
            await wait_status(client, item["run_id"], "succeeded")
        config = f"For {left['id']}: use model first/inspector with high reasoning."
        action = (
            f"For {right['id']}: use model first/recorder with low reasoning "
            "and inspect SOUTH_ONLY_527."
        )
        receipt = await send(client, goal, epoch, config + "\n" + action, "adjust-pair")
        (right_path, left_path) = (f"{ROOT}/tasks/{r['id']}" for r in (right, left))
        second = await successor(app, client, right_path, right["run_id"])
        await wait_status(client, second["run_id"], "succeeded")
        source = await source_record(client, goal, receipt)
        assert {
            r["task_id"]: r["requested_settings"]["model_ref"] for r in source["setting_changes"]
        } == {left["id"]: "first/inspector", right["id"]: "first/recorder"}
        (delivery,) = source["deliveries"]
        assert delivery["work_item_id"] == right["id"] and delivery["state"] == "delivered"
        assert (await client.get(left_path)).json()["run_id"] == left["run_id"]
        for item, expected in ((left, []), (right, [action])):
            rows = (await client.get(f"/api/v1/sessions/{item['session_id']}/messages")).json()[
                "items"
            ]
            assert [
                block["text"]
                for row in rows
                if row["role"] == "user" and receipt["input_id"] in row["source_ids"]
                for block in row["content_blocks"]
                if block["type"] == "text"
            ] == expected
            assert config not in str(rows)
            if item == left:
                assert action not in str(rows)


async def successor(app, client, path, previous):
    async with asyncio.timeout(10):
        while True:
            committed = app.state.connections.business.events_committed
            current = (await client.get(path)).json()
            if current["run_id"] != previous:
                return current
            await committed.wait()


async def test_settings_only_message_preserves_its_selected_report_without_starting_work(tmp_path):
    from sqlalchemy import delete

    from zeekagent.adapters.storage.internal.persistence.tables import idempotency
    from zeekagent.domain.hyper_inquiries import HyperReportReference

    emitted = False

    async def reply(_):
        nonlocal emitted
        if not emitted:
            emitted = True
            return tool_stream(
                [("report_to_coordinator", {"kind": "result", "summary": "Ledger checked."})]
            )
        return chat_stream()

    project = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Inspect ledger"}],
        main_reply=reply,
    ) as (app, client, *_):
        models(tmp_path)
        epoch, path, item = await open_task(app, client, project)
        await wait_status(client, item["run_id"], "succeeded")
        (report,) = (await client.get(path + "/reports")).json()["items"]
        selected = {name: report[name] for name in HyperReportReference.model_fields}
        url = f"{ROOT}/objectives/{item['objective_id']}/inputs"
        body = {
            "database_epoch": epoch,
            "text": "Use model first/alternate.",
            "continue_from": selected,
        }
        accepted = await client.post(url, json=body, headers=key("selected-setting"))
        assert accepted.status_code == 202, accepted.text
        source = await source_record(client, item["objective_id"], accepted.json())
        assert not source.get("deliveries") and source["delivery_state"] == "work_item_settings"
        assert source["setting_changes"][0]["task_id"] == item["id"]
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(
                delete(idempotency).where(idempotency.c.normalized_path == url)
            )
        replay = await client.post(url, json=body, headers=key("selected-setting"))
        assert replay.json() == accepted.json()
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(
                delete(idempotency).where(idempotency.c.normalized_path == url)
            )
        wrong = await client.post(
            url, json={**body, "continue_from": None}, headers=key("selected-setting")
        )
        assert (
            wrong.status_code == 409 and (await client.get(path)).json()["run_id"] == item["run_id"]
        )


async def test_settings_message_changes_the_next_model_and_current_permission_without_new_work(
    tmp_path,
):
    project = tmp_path / "ledger"
    calls = []

    async def reply(body):
        calls.append(body)
        if len(calls) == 1:
            return tool_stream([("ask_user", {"prompt": "Which row?"})])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Inspect ledger"}],
        main_reply=reply,
    ) as (app, client, *_):
        models(tmp_path)
        epoch, path, item = await open_task(app, client, project)
        run = await wait_status(client, item["run_id"], "waiting_input")
        goal = item["objective_id"]
        url = f"{ROOT}/objectives/{goal}"
        before = (await client.get(url)).json()
        text = f"For {item['id']}: use model alternate with high reasoning and read-only access."
        receipt = await send(client, goal, epoch, text, "settings")
        current = (await client.get(path)).json()
        original = await app.state.runs.configuration(run["id"])
        assert (
            current["requested_settings"]["model_ref"]
            == original.model_binding.provider_resource_id + "/alternate"
        )
        assert current["settings_revision"] == 2
        assert current["current_model_ref"] == "first/test-model"
        assert current["run_permission"] == "workspace_readonly"
        assert await send(client, goal, epoch, text, "settings") == receipt
        source = await source_record(client, goal, receipt)
        (change,) = source["setting_changes"]
        assert source["text"] == text and not source.get("deliveries")
        assert change["task_id"] == item["id"] and change["settings_revision"] == 2
        assert (change["model_effect"], change["permission_effect"]) == ("next_turn", "next_tool")
        assert (await client.get(url)).json()["requirements_revision"] == before[
            "requirements_revision"
        ]
        assert not await native_inputs(client, item["run_id"])
        (question,) = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
        await answer(client, run["id"], question, "Row two")
        finished = await wait_status(client, run["id"], "succeeded")
        assert finished["config_digest"] == run["config_digest"]
        assert [call["model"] for call in calls] == ["test-model", "test-model"]
        assert "write_file" not in {t["function"]["name"] for t in calls[-1].get("tools", [])}
        assert (await client.get(path)).json()["run_id"] == run["id"]


async def test_model_instruction_with_work_continues_the_same_development_once(tmp_path):
    project = tmp_path / "ledger"
    calls = []
    stages = []

    async def reply(body):
        if response := answer_empty_workspace(body, stages):
            return response
        calls.append(body)
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Inspect ledger"}],
        main_reply=reply,
    ) as (app, client, *_):
        models(tmp_path)
        epoch, path, first = await open_task(app, client, project)
        await wait_status(client, first["run_id"], "succeeded")
        text = (
            f"For {first['id']}: use model first/alternate with high reasoning, "
            "then check RECEIPT_610."
        )
        data = {"text": text, "database_epoch": epoch}
        post = await client.post(ROOT + "/objectives", json=data, headers=key("mixed"))
        assert post.status_code == 202, post.text
        assert post.json()["objective_id"] == first["objective_id"]
        second = await successor(app, client, path, first["run_id"])
        finished = await wait_status(client, second["run_id"], "succeeded")
        assert (finished["session_id"], finished["development_id"]) == (
            first["session_id"],
            first["development_id"],
        )
        assert [call["model"] for call in calls] == ["test-model", "alternate"]
        assert stages == EMPTY_REVIEW
        assert calls[-1]["reasoning_effort"] == "high" and "RECEIPT_610" in str(
            calls[-1]["messages"]
        )
        repeated = await client.post(ROOT + "/objectives", json=data, headers=key("mixed"))
        assert repeated.json() == post.json()
        source = await source_record(client, first["objective_id"], post.json())
        assert (
            source["setting_changes"][0]["task_id"]
            == source["deliveries"][0]["work_item_id"]
            == first["id"]
        )


async def test_settings_message_cannot_expand_an_original_readonly_grant(tmp_path):
    project = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path, [{"workspace_reference": str(project), "outcome": "Inspect ledger"}]
    ) as (app, client, *_):
        epoch, path, item = await open_task(app, client, project, permissions="workspace_readonly")
        await wait_status(client, item["run_id"], "succeeded")
        response = await client.post(
            f"{ROOT}/objectives/{item['objective_id']}/inputs",
            json={"text": f"For {item['id']}: grant full access.", "database_epoch": epoch},
            headers=key("elevate"),
        )
        assert response.status_code == 403, response.text
        after = (await client.get(path)).json()
        assert (
            after["run_id"] == item["run_id"]
            and after["settings_revision"] == item["settings_revision"]
        )
        assert after["run_permission"] == "workspace_readonly"


@pytest.mark.parametrize("global_message", [False, True], ids=["objective", "global"])
async def test_the_original_receipt_survives_cache_expiration_and_stopping_the_objective(
    tmp_path, global_message
):
    from sqlalchemy import delete

    from tests.api.test_hyperagent_dispatch import control
    from zeekagent.adapters.storage.internal.persistence.tables import idempotency

    project = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path, [{"workspace_reference": str(project), "outcome": "Inspect ledger"}]
    ) as (app, client, *_):
        models(tmp_path)
        epoch, _, item = await open_task(app, client, project)
        await wait_status(client, item["run_id"], "succeeded")
        goal = item["objective_id"]
        path = ROOT + "/objectives" if global_message else f"{ROOT}/objectives/{goal}/inputs"
        data = {"database_epoch": epoch, "text": f"For {item['id']}: use model first/alternate."}
        initial = await client.post(path, json=data, headers=key("persist"))
        assert initial.status_code == 202
        await control(client, goal, epoch, "stop")
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(
                delete(idempotency).where(
                    idempotency.c.normalized_path == path,
                    idempotency.c.key == "persist",
                )
            )
        replay = await client.post(path, json=data, headers=key("persist"))
        assert replay.status_code == 202 and replay.json() == initial.json()
        history = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
        assert [r["id"] for r in history if r["text"] == data["text"]] == [
            initial.json()["input_id"]
        ]


async def test_a_concurrent_editor_change_keeps_the_message_from_overwriting_the_newer_decision(
    tmp_path,
):
    from dataclasses import replace

    from tests.api.test_hyperagent_execution_settings import edit

    project = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path, [{"workspace_reference": str(project), "outcome": "Inspect ledger"}]
    ) as (app, client, *_):
        models(tmp_path)
        epoch, path, item = await open_task(app, client, project)
        await wait_status(client, item["run_id"], "succeeded")
        journal = app.state.hyperagent.objectives
        original = journal.settings_control
        entered, resume = asyncio.Event(), asyncio.Event()

        async def wait_for_editor(current, desired):
            captured = await original.resolve(current, desired)
            entered.set()
            await resume.wait()
            return captured

        journal.settings_control = replace(original, resolve=wait_for_editor)
        message = f"For {item['id']}: use model first/alternate with high reasoning."
        submitted = asyncio.create_task(
            client.post(
                f"{ROOT}/objectives/{item['objective_id']}/inputs",
                json={"database_epoch": epoch, "text": message},
                headers=key("older"),
            )
        )
        try:
            await asyncio.wait_for(entered.wait(), 5)
            saved = await edit(
                client, path, epoch, item, {"permission_level": "workspace_readonly"}, "newer"
            )
            assert saved.status_code == 200, saved.text
        finally:
            resume.set()
        result = await submitted
        assert (
            result.status_code == 409
            and result.json()["error"]["details"]["reason"] == "work_item_control_changed"
        )
        current = (await client.get(path)).json()
        assert (
            current["requested_settings"]["model_ref"] is None
            and current["run_permission"] == "workspace_readonly"
        )
        history = await client.get(f"{ROOT}/objectives/{item['objective_id']}/inputs")
        assert message not in [row["text"] for row in history.json()["items"]]


async def test_immediate_settings_do_not_restart_work_that_finished_during_validation(
    tmp_path,
):
    from dataclasses import replace

    project = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Inspect ledger"}],
        hold_execution=True,
    ) as (app, client, release, invoked, _):
        models(tmp_path)
        epoch, path, item = await open_task(app, client, project)
        await asyncio.wait_for(invoked.wait(), 8)
        journal = app.state.hyperagent.objectives
        original = journal.settings_control
        entered, resume = asyncio.Event(), asyncio.Event()

        async def prepare_while_finishing(target, desired):
            model = await original.resolve(target, desired)
            entered.set()
            await resume.wait()
            return model

        journal.settings_control = replace(original, resolve=prepare_while_finishing)
        text = f"For {item['id']}: immediately switch the model to first/alternate."
        pending = asyncio.create_task(send(client, item["objective_id"], epoch, text, "finished"))
        try:
            await asyncio.wait_for(entered.wait(), 8)
            release.set()
            await wait_status(client, item["run_id"], "succeeded")
        finally:
            resume.set()
            release.set()
        source = await source_record(client, item["objective_id"], await pending)
        assert source["setting_changes"][0]["model_effect"] == "next_turn"
        assert (
            not source.get("deliveries")
            and (await client.get(path)).json()["run_id"] == item["run_id"]
        )


@pytest.mark.parametrize(
    ("more_work", "transient"),
    [(False, False), (True, False), (True, True)],
    ids=["settings-only", "with-work", "retry-with-work"],
)
async def test_explicit_immediate_switch_settles_the_old_run_and_replaces_it_once(
    tmp_path, monkeypatch, more_work, transient
):
    from zeekagent.domain.errors import ErrorCode, ServiceError

    project = tmp_path / "ledger"
    started, release = asyncio.Event(), asyncio.Event()
    calls = []
    stages = []

    async def reply(body):
        if response := answer_empty_workspace(body, stages):
            return response
        calls.append(body)
        if len(calls) == 1:
            started.set()
            await release.wait()
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(project), "outcome": "Inspect ledger"}],
        main_reply=reply,
    ) as (app, client, *_):
        models(tmp_path)
        epoch, path, item = await open_task(app, client, project)
        failures = []
        if transient:
            prepare = app.state.runs.prepare_configuration

            async def interrupted_preparation(session, request):
                configuration = await prepare(session, request)
                if not failures and configuration.model_ref == "first/alternate":
                    failures.append(configuration.model_ref)
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Retry model preparation.",
                        409,
                        retryable=True,
                    )
                return configuration

            monkeypatch.setattr(app.state.runs, "prepare_configuration", interrupted_preparation)
        try:
            await asyncio.wait_for(started.wait(), 8)
            text = (
                f"\u7ed9 {item['id']}\uff1a\u7acb\u5373\u5c06\u6a21\u578b"
                "\u5207\u6362\u4e3a first/alternate\u3002"
            )
            if more_work:
                text += " Check the checksum RECEIVER_037."
            receipt = await send(client, item["objective_id"], epoch, text, "switch-now")
            source = await source_record(client, item["objective_id"], receipt)
            assert source["setting_changes"][0]["model_effect"] == "pending_restart"
            assert await send(client, item["objective_id"], epoch, text, "switch-now") == receipt
            assert bool(source.get("deliveries")) == more_work
        finally:
            release.set()
        await wait_status(client, item["run_id"], "cancelled")
        current = await successor(app, client, path, item["run_id"])
        new = await wait_status(client, current["run_id"], "succeeded")
        assert (new["session_id"], new["development_id"]) == (
            item["session_id"],
            item["development_id"],
        )
        assert [c["model"] for c in calls] == ["test-model", "alternate"]
        assert stages == (EMPTY_REVIEW if more_work else [])
        if transient:
            assert failures == ["first/alternate"]
            assert current.get("model_change_status") not in {"pending", "held"}
        if more_work:
            assert "RECEIVER_037" in str(calls[1]["messages"])
            rows = (await client.get(f"/api/v1/sessions/{item['session_id']}/messages")).json()[
                "items"
            ]
            (message,) = [
                row for row in rows if any(b.get("text") == text for b in row["content_blocks"])
            ]
            assert message["role"] == "user" and receipt["input_id"] in message["source_ids"]
            finished = await source_record(client, item["objective_id"], receipt)
            assert finished["deliveries"][0]["state"] == "delivered"
