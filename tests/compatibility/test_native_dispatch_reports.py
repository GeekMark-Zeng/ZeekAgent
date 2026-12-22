"""Settlement, progress and acceptance use different, persisted observations."""

import json
import os
import threading

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import API, local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import (
    MODEL,
    ROOT,
    install,
    objective,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_handoffs import NOTE, archive, assurance
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires an isolated native Windows profile.",
)


def updates(client, goal, purpose, *, expanded=True):
    path = ROOT + "/notifications?objective_id=" + goal
    if expanded:
        path += "&include_execution_summaries=true"
    page = resource(client, path)
    assert_design_schema("HyperNotificationPage", page)
    return [notice for notice in page["items"] if notice["purpose"] == purpose]


def proposal(paths, lines):
    return {
        "summary": "Review signed releases",
        "proposals": [
            {"outcome": "Check release " + name, "workspace_reference": str(path)}
            for name, path in paths.items()
        ],
        "dependencies": [],
        "source_assignments": [
            {"quote": line, "owner_index": n, "participant_indices": [n]}
            for n, line in enumerate(lines.values())
        ],
    }


def begin(client, endpoint, folders, request, *, paused=None):
    epoch = install(client, endpoint, dispatch=True)
    registered = {}
    for name, path in folders.items():
        path.mkdir()
        (path / "release.md").write_text(NOTE, encoding="utf-8")
        workspace = post(client, "/workspaces", {"root_path": str(path)})
        registered[workspace["id"]] = name
        if name == paused:
            policy = API + "/workspaces/" + workspace["id"] + "/hyperagent-policy"
            result = client.patch(
                policy,
                headers={
                    "If-Match": client.get(policy).headers["etag"],
                    "Idempotency-Key": "pause",
                },
                json={"database_epoch": epoch, "intake": "paused"},
            )
            assert result.status_code == 200
    path = objective(
        client,
        epoch,
        request,
        execution_settings={
            "permission_level": "workspace_full",
            "model_ref": MODEL,
            "harness_mode": "standard",
            "verification_strategy": "standard",
        },
    )
    goal = wait_plan(client, path)
    assert goal["planning"]["status"] == "proposed"
    listing = wait_for(
        client,
        ROOT + "/tasks?objective_id=" + goal["id"],
        lambda r: len(r["items"]) == len(folders),
    )
    tasks = {registered[r["workspace_id"]]: ROOT + "/tasks/" + r["id"] for r in listing["items"]}
    return epoch, path, goal["id"], tasks


def test_normal_summary_waits_for_a_queued_stop_and_preserves_each_execution_outcome(tmp_path):
    folders = {name: tmp_path / name for name in ["Shipping", "Quality", "Deferred"]}
    lines = {key: f'In "{p}", inspect release.md.' for key, p in folders.items()}

    def model(data):
        if "Propose the outcomes" in str(data["messages"][0]):
            return response(json.dumps(proposal(folders, lines)))
        if scope := _scope_request(data):
            return scope
        if "Check release Quality" in str(data["messages"]):
            return 400, b'{"error":{"message":"Test execution rejected."}}', "application/json"
        marked = _tool_messages(data)
        if not marked:
            return response(tool="read_file", name="read", path="release.md")
        if len(marked) == 1:
            return assurance([lines["Shipping"]], "release.md", False)
        return response("Checked the signed release.")

    with (
        native_client(tmp_path / "profile") as client,
        local_model(route(model)) as (endpoint, calls),
    ):
        epoch, path, goal, tasks = begin(
            client, endpoint, folders, "\n".join(lines.values()), paused="Deferred"
        )
        for name, expected in (("Shipping", "succeeded"), ("Quality", "failed")):
            active = wait_for(client, tasks[name], lambda item: item.get("run_id"))
            run = resource(client, "/runs/" + active["run_id"], FINAL)
            assert run["status"] == expected, run.get("reason")
        assert not updates(client, goal, "execution_summary")
        waiting = resource(client, tasks["Deferred"])
        assert not waiting.get("run_id")
        prior = len(calls)
        post(
            client,
            tasks["Deferred"] + "/stop",
            {"database_epoch": epoch, "objective_id": goal},
            headers={"If-Match": f'"{waiting["version"]}"'},
            status=202,
        )
        (summary,) = updates(client, goal, "execution_summary")
        assert summary["state"] == "recorded" and summary["source_count"] == 3
        results = summary["execution_summary"]
        assert [(item["workspace_name"], item["status"]) for item in results] == [
            ("Shipping", "completed"),
            ("Quality", "failed"),
            ("Deferred", "incomplete"),
        ]
        assert (
            results[0]["verification_status"] == "completed" and results[-1]["session_id"] is None
        )
        assert not updates(client, goal, "execution_summary", expanded=False)
        assert not updates(client, goal, "final")
        assert resource(client, path)["closure"] == "open"
        assert updates(client, goal, "execution_summary") == [summary]
        archive(client, "/workspaces/" + results[0]["workspace_id"])
        (old,) = updates(client, goal, "execution_summary")
        assert old["id"] == summary["id"] and old["execution_summary"][0]["session_id"] is None
        assert len(calls) == prior


def test_file_check_milestone_precedes_final_publication_without_a_progress_model_call(tmp_path):
    labels = {"Writer": tmp_path / "Writer"}
    lines = {"Writer": f'In "{labels["Writer"]}" write note.md containing the signed release.'}
    entered, proceed = threading.Event(), threading.Event()

    def exchange(data):
        if "Propose the outcomes" in str(data["messages"][0]):
            return response(json.dumps(proposal(labels, lines)))
        if scope := _scope_request(data):
            return scope
        marked = _tool_messages(data)
        if not marked:
            return response(tool="write_file", name="write", path="note.md", content=NOTE)
        if len(marked) == 1:
            return response(tool="read_file", name="read", path="note.md")
        if len(marked) == 2:
            return assurance([lines["Writer"]], "note.md", True)
        entered.set()
        assert proceed.wait(8)
        return response("Signed note delivered.")

    with (
        native_client(tmp_path / "profile") as client,
        local_model(route(exchange)) as (endpoint, calls),
    ):
        _, path, goal, tasks = begin(client, endpoint, labels, lines["Writer"])
        try:
            assert entered.wait(8)
            task = resource(client, tasks["Writer"])
            interim = updates(client, goal, "milestone")
            assert not updates(client, goal, "final") and not updates(
                client, goal, "execution_summary"
            )
        finally:
            proceed.set()
        run = resource(client, "/runs/" + task["run_id"], FINAL)
        assert run["status"] == "succeeded", run.get("reason")
        assert resource(client, path)["closure"] == "completed"
        (receipt,) = interim
        assert receipt["source"]["milestone"] == "checking" and receipt["source"]["count"] == 1
        assert receipt["source"]["task_id"] == task["id"] and "note.md" not in str(
            receipt["source"]
        )
        assert updates(client, goal, "milestone") == interim
        assert not updates(client, goal, "milestone", expanded=False)
        assert (
            len(updates(client, goal, "execution_summary"))
            == len(updates(client, goal, "final"))
            == 1
        )
        assert len(calls) == 6


def test_a_factual_rollup_uses_all_five_results_without_a_sixth_task_or_analysis(tmp_path):
    names = ["Blue", "Gold", "Violet", "Grey", "Green"]
    folders = {name: tmp_path / name for name in names}
    common = "Dispatch one independent task per workspace."
    lines = {name: f"{name}: check release.md." for name in names}
    request = "\n\n".join([common, *lines.values(), "Finally report the workspace results."])
    planned = proposal({name: name for name in names}, lines)
    summaries = {name: f"{name} read release.md. It records signed release 03." for name in names}
    calls_by_room = {name: [] for name in names}

    def simulate(data):
        role = str(data["messages"][0])
        if "Propose the outcomes" in role:
            return response(json.dumps(planned))
        if scope := _scope_request(data):
            return scope
        if any(k in role for k in ("HyperSynthesisAdvice", "SynthesisReview")):
            return response("{}")
        if "independent read-only verifier" in role:
            return response(tool="report_missing_evidence", reason="Unexpected independent review")
        (name,) = [k for k in names if lines[k] in str(data["messages"])]
        seen = _tool_messages(data)
        calls_by_room[name].append(len(seen))
        if not seen:
            return response(tool="read_file", name="read", path="release.md")
        assert seen[0]["text"].strip() == NOTE.strip()
        if len(seen) == 1:
            return assurance(
                ["Dispatch one independent task for this workspace.", lines[name]],
                "release.md",
                False,
            )
        if len(seen) == 2:
            return response(
                tool="report_to_coordinator",
                kind="result",
                name="findings",
                summary=summaries[name],
            )
        return response(summaries[name])

    with (
        native_client(tmp_path / "profile") as client,
        local_model(route(simulate)) as (endpoint, calls),
    ):
        _, path, goal, tasks = begin(client, endpoint, folders, request)
        for url in tasks.values():
            task = wait_for(client, url, lambda row: row.get("run_id"))
            run = resource(client, "/runs/" + task["run_id"], FINAL)
            assert run["status"] == "succeeded", run.get("reason")
        detail = resource(client, path)
        assert detail["closure"] == "completed", detail.get("synthesis")
        assert detail["work_item_count"] == 5 and detail["completion"]["outcome_count"] == 7
        outcomes = resource(
            client, path + "/deliveries/" + detail["completion"]["id"] + "/outcomes"
        )
        assert [row["state"] for row in outcomes["items"]].count("local_verified") == 6
        (shared,) = [item for item in outcomes["items"] if item.get("peer_evidence")]
        assert shared["requirement"] == common and len(shared["peer_evidence"]) == 4
        summaries_used = detail["synthesis"]["citations"]
        assert {v["quote"] for v in summaries_used} == set(summaries.values())
        assert all(v["claim_numbers"] == [1] for v in summaries_used)
        assert all(steps == [0, 1, 2, 3] for steps in calls_by_room.values())
        assert len(calls) == 26
        (batch,) = updates(client, goal, "execution_summary")
        assert len(batch["execution_summary"]) == 5
        assert len(updates(client, goal, "final")) == 1


def test_live_adoption_summarizes_only_the_new_owner_and_generation(tmp_path):
    from tests.compatibility.test_native_adoption import Case
    from tests.compatibility.test_native_runtime import run_path

    case = Case(tmp_path / "inventory", live=True)
    with local_model(route(case.reply)) as (url, _), native_client(tmp_path / "profile") as client:
        try:
            epoch = case.start(client, url)
            original = resource(client, run_path(case.private))
            case.path = objective(
                client,
                epoch,
                case.text,
                execution_settings={
                    "permission_level": "workspace_readonly",
                    "verification_strategy": "standard",
                },
            )
            goal = wait_plan(client, case.path)
            (case.target,) = resource(client, case.path + "/target-resolutions")["items"]
            case.choices = ROOT + "/adoption-candidates?resolution_id=" + case.target["id"]
            path = case.select(client, epoch)
            assert not updates(client, goal["id"], "execution_summary")
        finally:
            case.release.set()
        result = resource(client, run_path(case.private), FINAL)
        task = resource(client, path)
        assert result["id"] == task["run_id"] == original["id"]
        assert result["config_digest"] == original["config_digest"]
        assert result["generation"] > original["generation"]
        assert result["execution_limit"]["work_item_id"] == task["id"]
        (report,) = updates(client, goal["id"], "execution_summary")
        (entry,) = report["execution_summary"]
        assert entry["task_id"] == task["id"] and entry["session_id"] == task["session_id"]
        assert entry["status"] == ("completed" if result["status"] == "succeeded" else "failed")
