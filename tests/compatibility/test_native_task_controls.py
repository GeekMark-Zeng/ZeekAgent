"""Coordination control boundaries through the same public HTTP transport as Studio."""

import json
import os
import secrets
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import API, local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import (
    MODEL,
    ROOT,
    configure,
    dispatch_case,
    install,
    launch,
    objective,
    plan,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires built service."
)


def change(client, path, epoch, revision, data, *, status=200, key=None, method="PATCH"):
    result = client.request(
        method,
        API + path,
        headers={"Idempotency-Key": key or secrets.token_hex(16), "If-Match": f'"{revision}"'},
        json={"database_epoch": epoch, **data},
    )
    assert result.status_code == status, result.text
    return result.json()


def hold(client, epoch, task, action, **options):
    path = ROOT + "/tasks/" + task["id"] + "/" + action
    result = change(
        client,
        path,
        epoch,
        task["version"],
        {
            "objective_id": task["objective_id"],
            "session_id": task["session_id"],
            "run_id": task["run_id"],
        },
        method="POST",
        **options,
    )
    if "error" not in result:
        assert_design_schema("HyperTaskControlReceipt", result)
    return result


def settings(client, epoch, task, data, **options):
    path = ROOT + "/tasks/" + task["id"] + "/execution-settings"
    result = change(
        client,
        path,
        epoch,
        task["settings_revision"],
        {
            "control_epoch": task["control_epoch"],
            "objective_control_epoch": task["objective_control_epoch"],
            "expected_run_id": task["run_id"],
            **data,
        },
        **options,
    )
    if "error" not in result:
        assert_design_schema("HyperTaskSettingsReceipt", result)
    return result


def stage(client, endpoint, folder, text):
    epoch = install(client, endpoint)
    post(client, "/workspaces", {"root_path": str(folder)})
    path = objective(
        client,
        epoch,
        text,
        execution_settings={"model_ref": MODEL, "permission_level": "workspace_full"},
    )
    goal = wait_plan(client, path)
    (item,) = resource(client, ROOT + "/tasks?objective_id=" + goal["id"])["items"]
    return epoch, ROOT + "/tasks/" + item["id"], path


def test_resolving_ambiguous_names_requires_exact_frozen_selection(tmp_path):
    text = "Check the manifest under project."
    with local_model(route(lambda _: response(json.dumps(plan(text, "project"))))) as (
        endpoint,
        calls,
    ):
        with native_client(tmp_path / "profile") as client:
            epoch = install(client, endpoint)
            for who in ("source", "destination"):
                folder = tmp_path / who / "project"
                folder.mkdir(parents=True)
                post(client, "/workspaces", {"root_path": str(folder)})
            path = objective(client, epoch, text)
            assert wait_plan(client, path)["work_item_count"] == 0
            page = resource(client, path + "/target-resolutions")
            assert_design_schema("HyperTargetPage", page)
            (choice,) = page["items"]
            assert len(choice["candidates"]) == 2 and choice["state"] == "needs_choice"
            url = path + "/target-resolutions/" + choice["id"] + "/answer"
            change(
                client,
                url,
                epoch,
                choice["version"],
                {"text": "project"},
                status=422,
                method="POST",
            )
            saved = change(client, url, epoch, choice["version"], {"text": "2"}, method="POST")
            assert_design_schema("HyperTargetResolution", saved)
            assert saved["workspace"]["id"] == choice["candidates"][1]["id"]
            change(client, url, epoch, choice["version"], {"text": "1"}, status=412, method="POST")
            assert resource(client, path)["work_item_count"] == 1
        assert len(calls) == 1


@pytest.mark.parametrize(
    "action,expected", [("pause", "paused"), ("detach", "detached"), ("stop", "stopped")]
)
def test_control_fences_a_stale_dispatch_and_does_not_consume_capacity(tmp_path, action, expected):
    folder = tmp_path / "release"
    folder.mkdir()
    text = f'Read the signed manifest in "{folder}".'
    with local_model(route(lambda _: response(json.dumps(plan(text, folder))))) as (
        endpoint,
        calls,
    ):
        with native_client(tmp_path / "profile") as client:
            epoch, url, _ = stage(client, endpoint, folder, text)
            task = resource(client, url)
            receipt = hold(client, epoch, task, action, status=202, key="original")
            assert hold(client, epoch, task, action, status=202, key="original") == receipt
            hold(client, epoch, task, action, status=412)
            configure(client, dispatch_enabled=True)
            current = resource(client, url)
            assert current["state"] == expected and not current["run_id"]
            assert resource(client, ROOT)["capacity"]["managed_reserved"] == 0
            configure(client, dispatch_enabled=False)
            hold(client, epoch, current, "resume", status=202 if action == "pause" else 409)
            assert resource(client, url)["state"] == ("ready" if action == "pause" else expected)
        assert len(calls) == 1


def test_priority_needs_the_exact_goal_and_current_task_version(tmp_path):
    folder = tmp_path / "release"
    folder.mkdir()
    text = f'Inspect files in "{folder}".'
    with local_model(route(lambda _: response(json.dumps(plan(text, folder))))) as (endpoint, _):
        with native_client(tmp_path / "profile") as client:
            epoch, url, _ = stage(client, endpoint, folder, text)
            task = resource(client, url)
            change(
                client,
                url + "/priority",
                epoch,
                task["version"],
                {"priority": "urgent", "objective_id": "other"},
                status=409,
            )
            saved = change(
                client,
                url + "/priority",
                epoch,
                task["version"],
                {"priority": "urgent", "objective_id": task["objective_id"]},
            )
            assert_design_schema("HyperTaskPriorityReceipt", saved)
            assert resource(client, url)["priority"] == "urgent"


def test_resume_publishes_a_completed_review_exactly_once_without_new_requests(tmp_path):
    folder = tmp_path / "release"
    folder.mkdir()
    text, received, exchange = dispatch_case(folder)
    entered, release = Event(), Event()

    def block(data):
        if len(received) == 1:
            entered.set()
            assert release.wait(8)
        return exchange(data)

    with local_model(route(block)) as (endpoint, calls):
        with native_client(tmp_path / "profile") as client:
            try:
                path, url, task = launch(client, endpoint, folder, text)
                epoch = resource(client, ROOT)["database_epoch"]
                assert entered.wait(6)
                hold(client, epoch, task, "pause", status=202)
            finally:
                release.set()
            run = resource(client, "/runs/" + task["run_id"], FINAL)
            assert run["status"] == "succeeded", run
            final = resource(client, url)
            assert_design_schema("HyperTaskDetail", final)
            assert final["execution"]["delivery"]["verification_status"] == "completed"
            assert not resource(client, path).get("completion")
            hold(client, epoch, final, "resume", status=202)
            assert resource(client, path)["completion"]["outcome_count"] == 1
        assert len(calls) == 5


def test_permission_cannot_exceed_readonly_text_even_before_launch(tmp_path):
    folder = tmp_path / "release"
    folder.mkdir()
    text = f'Inspect files in "{folder}", read-only.'
    with local_model(route(lambda _: response(json.dumps(plan(text, folder))))) as (endpoint, _):
        with native_client(tmp_path / "profile") as client:
            epoch, url, _ = stage(client, endpoint, folder, text)
            item = resource(client, url)
            settings(client, epoch, item, {"permission_level": "full"}, status=403)
            settings(client, epoch, item, {"permission_level": "workspace_full"}, status=403)
            settings(
                client, epoch, item, {"expected_run_id": "other", "model_ref": MODEL}, status=409
            )
            receipt = settings(client, epoch, item, {"permission_level": "workspace_readonly"})
            assert receipt["requested_settings"]["permission_level"] == "workspace_readonly"
            settings(client, epoch, item, {"permission_level": "workspace_readonly"}, status=412)


def offer_models(client, endpoint):
    post(
        client,
        "/providers",
        {
            "definition": {
                "name": "controlled",
                "protocol": "openai_chat",
                "base_url": endpoint,
                "model_profiles": [
                    {
                        "name": name,
                        "context_window_tokens": 1_050_000,
                        "max_output_tokens": 128_000,
                        "vision": False,
                        "tool_calling": True,
                        "structured_output": False,
                    }
                    for name in ("fixture", "next")
                ],
            },
            "enabled": True,
            "write_scope": {"scope": "user"},
        },
    )
    return configure(client, enabled=True, dispatch_enabled=True, coordinator_model_ref=MODEL)


def open_signed_review(client, endpoint, folder, text):
    epoch = offer_models(client, endpoint)
    post(client, "/workspaces", {"root_path": str(folder)})
    path = objective(
        client,
        epoch,
        text,
        execution_settings={
            "model_ref": MODEL,
            "harness_mode": "sim",
            "permission_level": "workspace_full",
            "verification_strategy": "goal",
        },
    )
    goal = wait_plan(client, path)
    tasks = ROOT + "/tasks?objective_id=" + goal["id"]
    (task,) = wait_for(client, tasks, lambda v: v["items"] and v["items"][0]["state"] != "ready")[
        "items"
    ]
    url = ROOT + "/tasks/" + task["id"]
    item = resource(client, url)
    assert item.get("run_id"), item
    return epoch, path, url, item


def test_immediate_model_change_waits_for_settlement_before_creating_exactly_one_replacement(
    tmp_path,
):
    folder = tmp_path / "project"
    folder.mkdir()
    text, received, exchange = dispatch_case(folder)
    first = Event()
    release = Event()

    def chat(data):
        if data["model"] == "fixture" and received:
            first.set()
            assert release.wait(8)
            return response("Late original answer must never be published.")
        return exchange(data)

    with local_model(route(chat)) as (endpoint, calls):
        with native_client(tmp_path / "profile") as client:
            epoch, path, url, t = open_signed_review(client, endpoint, folder, text)
            assert first.wait(5)
            old = resource(client, "/runs/" + t["run_id"])
            assert old["status"] == "running", old
            task = resource(client, url)
            payload = {"model_ref": "controlled/next", "apply_mode": "stop_then_restart"}
            try:
                receipt = settings(client, epoch, task, payload, key="replace")
                blocked = wait_for(
                    client, url, lambda d: d["execution"]["run_status"] == "recovery_required"
                )
            finally:
                release.set()
            assert receipt["model_effect"] == "pending_restart"
            assert settings(client, epoch, task, payload, key="replace") == receipt
            assert_design_schema("HyperTaskDetail", blocked)
            assert blocked["activity"] == "review_required"
            assert blocked["run_id"] == old["id"] and blocked["model_change_status"] == "pending"
            assert len(calls) == 2
            unknown = resource(
                client, f"/sessions/{task['session_id']}/runs/{old['id']}/unknown-operations"
            )
            (op,) = unknown["items"]
            evidence = (
                client.post(
                    API + "/artifacts",
                    files={"file": ("status.txt", b"Cancelled at service", "text/plain")},
                    headers={"Idempotency-Key": "evidence"},
                )
                .raise_for_status()
                .json()
            )
            resolve = "/operations/" + op["id"] + "/resolutions"
            record = {
                "outcome": "abort",
                "note": "Checked provider log. Discard original response.",
                "evidence_artifact_ids": [evidence["id"]],
                "action_digest": op["action_digest"],
                "expected_version": op["version"],
            }
            change(
                client,
                resolve,
                epoch,
                op["version"],
                {**record, "action_digest": "sha256:" + "0" * 64},
                method="POST",
                status=409,
            )
            change(
                client,
                resolve,
                epoch,
                op["version"],
                {**record, "evidence_artifact_ids": ["missing"]},
                method="POST",
                status=404,
            )
            done = change(
                client, resolve, epoch, op["version"], record, method="POST", key="local-resolution"
            )
            assert done["status"] == "failed"
            assert (
                change(
                    client,
                    resolve,
                    epoch,
                    op["version"],
                    record,
                    method="POST",
                    key="local-resolution",
                )
                == done
            )
            fresh = wait_for(
                client,
                url,
                lambda d: d["run_id"] != t["run_id"] or d.get("model_change_status") == "held",
            )
            assert fresh["run_id"] != t["run_id"], fresh
            assert (
                fresh["session_id"] == task["session_id"]
                and fresh["development_id"] == task["development_id"]
            )
            assert resource(client, "/runs/" + old["id"])["status"] == "cancelled"
            assert resource(client, "/runs/" + fresh["run_id"], FINAL)["status"] == "succeeded"
            assert resource(client, path)["completion"]["outcome_count"] == 1
        assert [request["model"] for _, _, request in calls] == ["fixture", "fixture"] + [
            "next"
        ] * 4


def test_personal_continuation_of_managed_work_preserves_limits_and_uses_staged_model(tmp_path):
    from tests.compatibility.test_native_acceptance import assignment, reviewer

    folder = tmp_path / "project"
    folder.mkdir()
    text, _, exchange = dispatch_case(folder)

    def verify_all(data):
        if data["model"] == "next" and reviewer(data) and data["messages"][-1]["role"] == "tool":
            claims = assignment(data)["assigned"]
            assert {r["requirement"] for r in claims} == {text, "Check the same manifest again."}
            return response(
                tool="submit_verification",
                name="review-both",
                observations=[
                    {
                        "criterion_id": row["criterion_id"],
                        "finding": "Signed manifest required.",
                        "citations": [{"path": "policy.md", "quote": "signed manifest"}],
                    }
                    for row in claims
                ],
            )
        return exchange(data)

    with local_model(route(verify_all)) as (endpoint, calls):
        with native_client(tmp_path / "profile") as client:
            epoch, _, url, t = open_signed_review(client, endpoint, folder, text)
            old = resource(client, "/runs/" + t["run_id"], FINAL)
            assert old["status"] == "succeeded", old
            task = resource(client, url)
            settings(client, epoch, task, {"model_ref": "controlled/next"})
            session = "/sessions/" + t["session_id"]
            reply = post(
                client,
                session + "/turns",
                {
                    "development_id": task["development_id"],
                    "development_action": "continue",
                    "input": {
                        "content_blocks": [
                            {"type": "text", "text": "Check the same manifest again."}
                        ]
                    },
                },
                status=202,
            )
            next_run = resource(client, "/runs/" + reply["run_id"], FINAL)
            assert next_run.get("execution_limit", {}).get("work_item_id") == t["id"], next_run
            assert next_run["execution_limit"]["permission_level"] == "workspace_readonly"
            assert next_run["status"] == "succeeded", next_run
            assert resource(client, url)["run_id"] == next_run["id"]
            assert calls[5][2]["model"] == "next"
            assert resource(client, session)["model_ref"] == MODEL


@pytest.mark.parametrize("first,allowed", [("stop", False), ("pause", True)])
def test_detachment_cannot_revive_a_stopped_mandate_or_drop_the_previous_intent(
    tmp_path, first, allowed
):
    folder = tmp_path / "release"
    folder.mkdir()
    text = f'Inspect the manifest in "{folder}".'
    with local_model(route(lambda _: response(json.dumps(plan(text, folder))))) as (endpoint, _):
        with native_client(tmp_path / "profile") as client:
            epoch, url, _ = stage(client, endpoint, folder, text)
            receipt = hold(client, epoch, resource(client, url), first, status=202)
            next_item = resource(client, url)
            hold(client, epoch, next_item, "detach", status=202 if allowed else 409)
            check = resource(client, url)
            assert check["intent"] == receipt["intent"]
            assert check["management_state"] == ("detached" if allowed else "managed")
