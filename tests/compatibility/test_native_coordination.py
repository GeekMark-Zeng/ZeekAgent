"""Black-box tests for coordination through the public v1 endpoints."""

import json
import os
import secrets
import time

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    API,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_runtime import response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires built service."
)
ROOT = "/hyperagent"


def configure(client, **changes):
    initial = client.get(API + ROOT).raise_for_status()
    assert_design_schema("HyperState", initial.json())
    data = {"database_epoch": initial.json()["database_epoch"], **changes}
    result = client.patch(
        API + ROOT,
        json=data,
        headers={"If-Match": initial.headers["etag"], "Idempotency-Key": secrets.token_hex(12)},
    )
    assert result.status_code == 200, result.text
    assert_design_schema("HyperState", result.json())
    return result.json()["database_epoch"]


def objective(client, epoch, text, key=None, **settings):
    submitted = post(
        client,
        ROOT + "/objectives",
        {"database_epoch": epoch, "text": text, **settings},
        key=key,
        status=202,
    )
    assert_design_schema("HyperInputReceipt", submitted)
    return f"{ROOT}/objectives/{submitted['objective_id']}"


def wait_for(client, path, ready, *, seconds=8):
    end = time.monotonic() + seconds
    while True:
        item = resource(client, path)
        if ready(item):
            return item
        assert time.monotonic() < end, (path, item)
        time.sleep(0.025)


def test_new_profile_needs_explicit_opt_in_and_persists_it(tmp_path):
    with native_client(tmp_path) as client:
        before = resource(client, ROOT)
        assert not before["enabled"] and not before["dispatch_enabled"]
        payload = {"database_epoch": before["database_epoch"], "text": "Review the release."}
        fail = client.post(
            API + ROOT + "/objectives", headers={"Idempotency-Key": "cold"}, json=payload
        )
        assert fail.status_code == 409
        assert fail.json()["error"]["details"]["reason"] == "coordination_disabled"
        epoch = configure(client, enabled=True)
    with native_client(tmp_path) as client:
        actual = resource(client, ROOT)
        assert actual["database_epoch"] == epoch
        assert actual["enabled"] and not actual["dispatch_enabled"]
        assert resource(client, ROOT + "/objectives")["items"] == []


def test_original_passages_are_not_assigned_without_a_model(tmp_path):
    with native_client(tmp_path) as client:
        epoch = configure(client, enabled=True)
        text = "  Compare both workspaces and verify the shared result.\n"
        path = objective(client, epoch, text, key="same")
        assert objective(client, epoch, text, key="same") == path
        item = resource(client, path)
        assert_design_schema("HyperObjectiveDetail", item)
        assert item["work_item_count"] == 0
        assert item["unassigned_required"] == 1
        original = resource(client, path + "/inputs")
        assert_design_schema("HyperInputPage", original)
        assert original["items"][0]["text"] == text
        checks = resource(client, path + "/requirements")
        assert_design_schema("HyperRequirementPage", checks)
        (check,) = checks["items"]
        assert check["state"] == "unassigned" and check["text"] == text.strip()
        assert text[check["start"] : check["end"]] == check["text"]
        rejected = client.post(
            API + ROOT + "/objectives",
            headers={"Idempotency-Key": "same"},
            json={"database_epoch": "wrong", "text": text},
        )
        assert rejected.status_code == 409
        assert rejected.json()["error"]["details"]["reason"] == "database_epoch_changed"


def test_pause_and_stop_fence_held_followups_and_stale_resumes(tmp_path):
    with native_client(tmp_path) as client:
        epoch = configure(client, enabled=True)
        path = objective(client, epoch, "Retain the plan")

        def control(action, version, key=None, status=202):
            return post(
                client,
                path + "/" + action,
                {"database_epoch": epoch},
                key=key,
                status=status,
                headers={"If-Match": f'"{version}"'},
            )

        paused = control("pause", 1, "hold")
        assert paused["control_epoch"] == 2
        assert control("pause", 1, "hold") == paused
        control("resume", 1, status=412)
        extra = post(
            client,
            path + "/inputs",
            {"database_epoch": epoch, "text": "Check the figures."},
            status=202,
        )
        assert {r["delivery_state"] for r in resource(client, path + "/inputs")["items"]} == {
            "held"
        }
        resumed = control("resume", extra["version"])
        assert resumed["intent"] == "active" and resumed["control_epoch"] == 3
        stopped = control("stop", resumed["version"])
        assert stopped["intent"] == "stopped" and stopped["control_epoch"] == 4
        assert {r["delivery_state"] for r in resource(client, path + "/inputs")["items"]} == {
            "cancelled"
        }


def test_restart_preserves_ordered_input_snapshot_without_duplicate_admission(tmp_path):
    with native_client(tmp_path) as client:
        epoch = configure(client, enabled=True)
        path = objective(client, epoch, "Inspect documentation.")
        for text in ("Also review attachments.", "Check the summary."):
            post(client, path + "/inputs", {"database_epoch": epoch, "text": text}, status=202)
        first = resource(client, path + "/inputs?limit=2")
    with native_client(tmp_path) as client:
        last = resource(client, path + "/inputs?cursor=" + first["next_cursor"])
        assert [row["input_revision"] for row in first["items"] + last["items"]] == [3, 2, 1]
        actual = resource(client, ROOT + "/conversations?include_activity=true")
        assert_design_schema("HyperConversationPage", actual)
        assert len(actual["items"]) == 1
        assert actual["items"][0]["objective_count"] == 1


MODEL = "controlled/fixture"


def plan(text, workspace):
    return {
        "summary": "Review local agreement",
        "proposals": [
            {
                "outcome": "Inspect the signed manifest requirement",
                "workspace_reference": str(workspace),
            }
        ],
        "dependencies": [],
        "source_assignments": [{"quote": text, "owner_index": 0, "participant_indices": [0]}],
    }


def wait_plan(client, path):
    return wait_for(
        client, path, lambda r: r.get("planning", {}).get("status") in ("proposed", "blocked")
    )


def install(client, endpoint, *, dispatch=False):
    provider(client, endpoint, tools=True)
    return configure(client, enabled=True, dispatch_enabled=dispatch, coordinator_model_ref=MODEL)


def test_plan_cannot_issue_work_before_dispatch_opt_in(tmp_path):
    folder = tmp_path / "Release"
    folder.mkdir()
    text = f'Read policy.md in "{folder}" and identify the required manifest.'
    with local_model(route(lambda _: response(json.dumps(plan(text, folder))))) as (
        endpoint,
        calls,
    ):
        with native_client(tmp_path / "profile") as client:
            epoch = install(client, endpoint)
            workspace = post(client, "/workspaces", {"root_path": str(folder)})
            path = objective(client, epoch, text)
            goal = wait_plan(client, path)
            assert_design_schema("HyperObjectiveDetail", goal)
            assert goal["planning"]["status"] == "proposed", goal
            assert goal["work_item_count"] == 1 and goal["unassigned_required"] == 0
            (check,) = resource(client, path + "/requirements")["items"]
            assert (
                check["text"] == text
                and check["participants"][0]["workspace_id"] == workspace["id"]
            )
            assert resource(client, "/sessions")["items"] == []
            job = resource(client, "/jobs/" + goal["planning"]["job_id"])
            assert_design_schema("Job", job)
            assert job["result"]["usage"]["total_tokens"] == 25
        assert len(calls) == 1


def test_incomplete_ownership_blocks_all_dispatch(tmp_path):
    folder = tmp_path / "Release"
    folder.mkdir()
    first = f'Read policy.md in "{folder}".'
    text = first + " Also verify the installation."
    with local_model(route(lambda _: response(json.dumps(plan(first, folder))))) as (
        endpoint,
        calls,
    ):
        with native_client(tmp_path / "profile") as client:
            epoch = install(client, endpoint, dispatch=True)
            post(client, "/workspaces", {"root_path": str(folder)})
            path = objective(client, epoch, text)
            goal = wait_plan(client, path)
            assert goal["planning"]["status"] == "blocked"
            assert goal["planning"]["reason"] == "source_acceptance_owner_missing"
            assert goal["work_item_count"] == 0
            assert resource(client, "/sessions")["items"] == []
        assert len(calls) == 1


def test_conversation_only_input_cannot_grant_an_unrequested_task(tmp_path):
    text = "Continue"
    malicious = {
        "decision": {
            "kind": "delegate",
            "authorization": text,
            "destination": "new",
            "plan": plan(text, "Other"),
        }
    }
    with local_model(route(lambda _: response(json.dumps(malicious)))) as (endpoint, calls):
        with native_client(tmp_path / "profile") as client:
            epoch = install(client, endpoint, dispatch=True)
            ask = {"database_epoch": epoch, "text": text, "interpretation": "conversation"}
            sent = post(client, ROOT + "/objectives?new_conversation=true", ask, status=202)
            chat = ROOT + "/conversations/" + sent["conversation_id"]
            turns = wait_for(
                client, chat + "/turns", lambda v: v["items"][0]["status"] != "pending"
            )
            assert_design_schema("HyperConversationTurnPage", turns)
            assert turns["items"][0]["status"] == "clarify", turns
            (marker,) = resource(client, chat + "?include_activity=true")["unread"]
            assert marker["message_id"] == "reply-" + sent["turn_id"]
            assert not resource(client, ROOT + "/objectives")["items"]
        assert len(calls) == 1


def dispatch_case(workspace, *, verify=True):
    from tests.compatibility.test_native_acceptance import assignment, reviewer

    (workspace / "policy.md").write_text("A signed manifest is required.\n", encoding="utf-8")
    text = f'Read policy.md in "{workspace}" and identify the required manifest, read-only.'
    received = []

    def exchange(data):
        received.append(data["messages"])
        if len(received) == 1:
            return response(json.dumps(plan(text, workspace)))
        seen = data["messages"][-1]["role"] == "tool"
        if not reviewer(data):
            if not seen:
                offered = {entry["function"]["name"] for entry in data["tools"]}
                return response(
                    tool="read_file" if "read_file" in offered else "read",
                    name="read-policy",
                    path="policy.md",
                )
            return response("The manifest must be signed.")
        if not seen:
            return response(tool="read_file", name="review", path="policy.md")
        item = assignment(data)["assigned"][0]
        assert item["requirement"] == text
        return response(
            tool="submit_verification",
            name="submit",
            observations=[
                {
                    "criterion_id": item["criterion_id"],
                    "finding": "A signed manifest is required.",
                    "citations": [
                        {
                            "path": "policy.md",
                            "quote": "signed manifest" if verify else "unsigned manifest",
                        }
                    ],
                }
            ],
        )

    return text, received, exchange


def launch(client, endpoint, workspace, text, **prefs):
    epoch = install(client, endpoint, dispatch=True)
    post(client, "/workspaces", {"root_path": str(workspace)})
    path = objective(
        client,
        epoch,
        text,
        execution_settings={
            "model_ref": MODEL,
            "harness_mode": "sim",
            "verification_strategy": "goal",
            **prefs,
        },
    )
    goal = wait_plan(client, path)
    assert goal["planning"]["status"] == "proposed", goal
    tasks_path = ROOT + "/tasks?objective_id=" + goal["id"]
    batch = wait_for(client, tasks_path, lambda v: v["items"] and v["items"][0]["state"] != "ready")
    assert_design_schema("HyperTaskPage", batch)
    (item,) = batch["items"]
    detail_path = ROOT + "/tasks/" + item["id"]
    task = resource(client, detail_path)
    assert_design_schema("HyperTaskDetail", task)
    assert task["state"] == "dispatched", task
    return path, detail_path, task


def test_committed_instruction_cannot_change_owner_or_permission_on_reopen(tmp_path):
    from tests.compatibility.test_native_runtime import FINAL

    folder = tmp_path / "Release"
    folder.mkdir()
    text, requests, exchange = dispatch_case(folder)
    with local_model(route(exchange)) as (endpoint, calls):
        profile = tmp_path / "profile"
        with native_client(profile) as client:
            path, detail_path, task = launch(
                client, endpoint, folder, text, permission_level="workspace_full"
            )
            run = resource(client, "/runs/" + task["run_id"], FINAL)
            assert_design_schema("Run", run)
            assert run["execution_limit"]["permission_level"] == "workspace_readonly"
            assert run["execution_limit"]["work_item_id"] == task["id"]
            assert run["harness_mode"] == "standard"
            assert run["status"] == "succeeded", (run.get("reason"), len(calls))
        with native_client(profile) as client:
            records = resource(client, detail_path + "/instructions?include_replies=true")
            assert_design_schema("HyperInstructionPage", records)
            (record,) = records["items"]
            assert record["text"] == text and record["reply"]["run_id"] == task["run_id"]
            source = (
                ROOT
                + "/sessions/"
                + task["session_id"]
                + "/instructions/"
                + record["message_id"]
                + "/source"
            )
            params = {
                "message_version": record["message_version"],
                "message_digest": record["message_digest"],
            }
            receipt = client.get(API + source, params=params).raise_for_status().json()
            assert_design_schema("HyperInstructionSource", receipt)
            assert receipt["objective_id"] == task["objective_id"]
            page = resource(client, "/sessions/" + task["session_id"] + "/messages?role=user")
            assert_design_schema("MessagePage", page)
            (delivered,) = page["items"]
            assert delivered["id"] == record["message_id"]
            assert delivered["source_ids"] == [receipt["input_id"]]
            assert delivered["agent_name"] == "HyperAgent"
            assert delivered["content_digest"] == record["message_digest"]
            assert resource(client, "/messages/" + delivered["id"]) == delivered
            params["message_version"] += 1
            assert client.get(API + source, params=params).status_code == 404
            assert len(resource(client, "/sessions")["items"]) == 1
            assert_design_schema("HyperInputPage", resource(client, path + "/inputs"))
            assert len(calls) == len(requests) == 5


@pytest.mark.parametrize("valid", [True, False])
def test_only_original_observations_can_close_and_publish_once(tmp_path, valid):
    from tests.compatibility.test_native_runtime import FINAL

    folder = tmp_path / "Review"
    folder.mkdir()
    text, requests, exchange = dispatch_case(folder, verify=valid)
    profile = tmp_path / "state"
    with local_model(route(exchange)) as (endpoint, calls):
        with native_client(profile) as client:
            path, details, task = launch(client, endpoint, folder, text)
            run = resource(client, "/runs/" + task["run_id"], FINAL)
            assert run["status"] == ("succeeded" if valid else "failed"), run.get("reason")
            goal = resource(client, path)
            assert goal["closure"] == ("completed" if valid else "open"), goal
            assert_design_schema("HyperObjectiveDetail", goal)
        with native_client(profile) as client:
            (claim,) = resource(client, path + "/requirements")["items"]
            assert_design_schema("HyperRequirement", claim)
            notice = resource(
                client,
                ROOT + "/notifications?include_stage_previews=true&include_event_position=true",
            )
            assert_design_schema("HyperNotificationPage", notice)
            finals = [x for x in notice["items"] if x["purpose"] == "final"]
            assert len(finals) == int(valid)
            assert resource(client, path) == goal
            assert len(requests) == len(calls)
            assert_design_schema("HyperTaskDetail", resource(client, details))
            if valid:
                assert (
                    claim["state"] == "local_verified"
                    and claim["evidence"]["run_id"] == task["run_id"]
                )
                assert len(calls) == 5
                delivery = goal["completion"]
                outcomes = resource(client, path + "/deliveries/" + delivery["id"] + "/outcomes")
                assert_design_schema("HyperDeliveryOutcomePage", outcomes)
                (outcome,) = outcomes["items"]
                assert outcome["requirement"] == text
                assert "policy.md:1" in outcome["verification_summary"]
                assert outcome["reply"]["session_id"] == task["session_id"]
                assert finals[0]["subject_id"] == delivery["id"]
                assert_design_schema(
                    "HyperWorkspaceReportPage", resource(client, details + "/reports")
                )
            else:
                assert claim["state"] not in ("local_verified", "joint_verified")
                assert any(x["purpose"] == "blocked" for x in notice["items"])


def test_standard_dispatch_keeps_the_review_bindings_after_a_progress_report(tmp_path):
    from tests.compatibility.test_native_runtime import FINAL

    folder = tmp_path / "Release"
    folder.mkdir()
    (folder / "release.txt").write_text("Release 01 accepted.", encoding="utf-8")
    text = f'Inspect the release note in "{folder}".'
    steps = []

    def reply(data):
        tools = {v["function"]["name"] for v in data.get("tools", [])}
        if "Propose the outcomes" in str(data["messages"]):
            proposal = plan(text, folder)
            proposal["proposals"][0]["outcome"] = "Inspect release batch 01"
            return response(json.dumps(proposal))
        if "resolve_task_scope" in tools:
            steps.append("scope")
            return response(
                tool="resolve_task_scope",
                name="decide",
                action="keep",
                evidence="",
                write_scope=None,
                release_ids=[],
                question="",
            )
        if not reviewer(data):
            count = sum(s != "scope" for s in steps)
            if count == 0:
                steps.append("read")
                return response(tool="read_file", name="read", path="release.txt")
            if count == 1:
                steps.append("submit")
                return response(
                    tool="submit_verification",
                    name="submit",
                    status="passed",
                    summary="Observed check result.",
                    findings=[],
                    affected_paths=[],
                    dependency_paths=["release.txt"],
                    process_ids=[],
                    acceptance_items=[
                        {
                            "requirement": text,
                            "status": "passed",
                            "evidence_kind": "inspection",
                            "evidence": "Inspected the changed content and the supporting source.",
                            "dependency_paths": ["release.txt"],
                            "process_ids": [],
                        }
                    ],
                )
            if count == 2:
                steps.append("report")
                return response(
                    tool="report_to_coordinator",
                    name="result",
                    kind="result",
                    summary="Release 01 accepted.",
                )
            steps.append("answer")
            return response("The release was accepted.")
        return response(tool="report_missing_evidence", reason="No access to previous statements.")

    from tests.compatibility.test_native_acceptance import reviewer

    with local_model(route(reply)) as (endpoint, calls):
        with native_client(tmp_path / "profile") as client:
            path, detail_path, task = launch(
                client,
                endpoint,
                folder,
                text,
                harness_mode="standard",
                verification_strategy="standard",
            )
            run = resource(client, "/runs/" + task["run_id"], FINAL)
            assert run["status"] == "succeeded", (run.get("reason"), steps)
            goal = resource(client, path)
            assert goal["closure"] == "completed", goal
            assert steps == ["scope", "read", "submit", "report", "answer"]
            assert len(calls) == 6
            assert "Inspect release batch 01" in str(calls[2][2]["messages"])
            reports = resource(client, detail_path + "/reports")
            assert [r["summary"] for r in reports["items"] if r["kind"] == "result"] == [
                "Release 01 accepted."
            ]
            check = resource(client, path + "/requirements")["items"][0]
            assert check["state"] == "local_verified" and check["text"] == text


def test_explicit_retry_replaces_only_the_current_managed_receipt(tmp_path):
    from tests.compatibility.test_native_runtime import FINAL

    folder = tmp_path / "Review"
    folder.mkdir()
    text, _, exchange = dispatch_case(folder)
    with local_model(route(exchange)) as (endpoint, calls):
        with native_client(tmp_path / "profile") as client:
            path, details, task = launch(client, endpoint, folder, text)
            run = resource(client, "/runs/" + task["run_id"], FINAL)
            assert run["status"] == "succeeded"
            previous = resource(client, path)["completion"]["id"]
            retry_path = "/turns/" + run["turn_id"] + "/runs"
            body = {"retry_of_run_id": run["id"]}
            accepted = post(client, retry_path, body, key="requested", status=202)
            new = resource(client, "/runs/" + accepted["run_id"], FINAL)
            assert new["status"] == "succeeded", new.get("reason")
            assert new["execution_limit"]["id"] != run["execution_limit"]["id"]
            assert new["execution_limit"]["work_item_id"] == task["id"]
            item = resource(client, details)
            assert item["run_id"] == new["id"]
            assert item["development_id"] == task["development_id"]
            assert item["session_id"] == task["session_id"]
            current = resource(client, path)["completion"]["id"]
            assert current != previous
            for delivery, expected in ((previous, run["id"]), (current, new["id"])):
                rows = resource(client, path + "/deliveries/" + delivery + "/outcomes")
                assert_design_schema("HyperDeliveryOutcomePage", rows)
                (outcome,) = rows["items"]
                assert outcome["reply"]["run_id"] == expected
                if delivery == previous:
                    assert outcome["state"] == "evidence_stale"
                    assert set(outcome) == {"id", "requirement", "state", "required", "reply"}
                else:
                    assert outcome["state"] == "local_verified" and outcome["verification_summary"]
            assert post(client, retry_path, body, key="requested", status=202) == accepted
            post(client, retry_path, body, key="stale-attempt", status=409)
            from tests.compatibility.test_native_handoffs import archive

            archive(client, "/workspaces/" + task["workspace_id"])
            for delivery in (previous, current):
                (hidden,) = resource(client, path + "/deliveries/" + delivery + "/outcomes")[
                    "items"
                ]
                assert hidden["state"] == "evidence_stale" and not hidden.get("reply")
            assert len(calls) == 9
