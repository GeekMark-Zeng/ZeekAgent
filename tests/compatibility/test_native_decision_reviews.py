"""An automatic decision review is tied to its triggering workspace publication."""

import json
import os
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import API, local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import (
    MODEL,
    ROOT,
    configure,
    launch,
    objective,
    plan,
    wait_for,
)
from tests.compatibility.test_native_dispatch_reports import begin, proposal
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_handoffs import NOTE, assurance, submit
from tests.compatibility.test_native_hyper_experience import PRIVATE, work
from tests.compatibility.test_native_hyper_outputs import only_result
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Native service required"
)

QUESTION = "Choose the signed release or the previous version."
ADVICE = "Ask the release owner to confirm."


def advice(sources, **extra):
    return response(
        tool="HyperReviewAdvice", summary=ADVICE, source_numbers=sources, next_steps=[], **extra
    )


def fixture(tmp_path, reports, review, *, before_report=None):
    folder = tmp_path / "Release"
    text, workspace = work(folder, [], reports=[summary for kind, summary in reports])
    kinds = iter(kind for kind, _ in reports)
    decisions = []

    def answer(data):
        if "Analyze the workspace reports" in str(data["messages"][0]):
            only_result(data, "HyperReviewAdvice")
            assert PRIVATE not in str(data["messages"])
            body = json.loads(data["messages"][-1]["content"])
            decisions.append(body)
            return review(body)
        result = workspace(data)
        for call in result["choices"][0]["message"].get("tool_calls", []):
            channel = call["function"]
            if channel["name"] == "report_to_coordinator":
                report = json.loads(channel["arguments"])
                report["kind"] = next(kinds)
                if before_report:
                    before_report(report)
                channel["arguments"] = json.dumps(report)
        return result

    def start(client, endpoint):
        return launch(
            client,
            endpoint,
            folder,
            text,
            harness_mode="standard",
            verification_strategy="standard",
        )

    return start, route(answer), decisions


def read_review(client, path, report):
    result = wait_for(
        client,
        path + "/reviews/" + report["review_id"],
        lambda item: item["status"] not in {"queued", "running"},
    )
    assert_design_schema("HyperInquiryReceipt", result)
    return result


def test_only_a_decision_report_starts_a_durable_review_without_a_new_message(tmp_path):
    reports = [("progress", "Checking."), ("needs_decision", QUESTION), ("result", "Checked.")]
    start, responder, decisions = fixture(
        tmp_path, reports, lambda data: advice(data["required_sources"])
    )
    with local_model(responder) as (url, calls):
        with native_client(tmp_path / "profile") as client:
            path, details, task = start(client, url)
            assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
            page = resource(client, details + "/reports")
            assert_design_schema("HyperWorkspaceReportPage", page)
            (decision,) = [row for row in page["items"] if row.get("review_id")]
            assert decision["kind"] == "needs_decision"
            result = read_review(client, path, decision)
            assert result["status"] == "answered", result
            assert result["analysis"]["summary"] == ADVICE
            (cited,) = result["analysis"]["source_numbers"]
            assert result["sources"][cited - 1]["id"] == decision["id"]
            assert result["snapshot"]["plan_revision"] == 1
            (prompt,) = decisions
            assert prompt["required_sources"] == [cited]
            assert prompt["reports"][cited - 1]["summary"] == QUESTION
            assert len(resource(client, path + "/inputs")["items"]) == 1
            assert resource(client, path)["closure"] == "completed"
            assert (
                client.get(API + ROOT + "/objectives/missing/reviews/" + result["id"]).status_code
                == 404
            )
            count = len(calls)
        with native_client(tmp_path / "profile") as client:
            assert read_review(client, path, decision) == result
            assert resource(client, details + "/reports") == page
            assert len(calls) == count


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("omitted", "missing_decision_source"),
        ("duplicate", "invalid_report_citation"),
        ("invented", "invalid_report_citation"),
        ("changes", "invalid_acceptance_assignment"),
    ],
)
def test_an_unbound_decision_cannot_change_ownership_or_answer_a_report(tmp_path, fault, reason):
    def reject(data):
        (source,) = data["required_sources"]
        if fault == "omitted":
            return advice(
                [next(row["number"] for row in data["reports"] if row["kind"] == "progress")]
            )
        if fault == "duplicate":
            return advice([source, source])
        if fault == "invented":
            return advice([len(data["reports"]) + 1])
        return advice([source], assignments=[{"owner_task_id": "another-task"}])

    reports = [("progress", "Checking."), ("needs_decision", QUESTION)]
    start, responder, decisions = fixture(tmp_path, reports, reject)
    with local_model(responder) as (url, _), native_client(tmp_path / "profile") as client:
        path, details, task = start(client, url)
        assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
        (decision,) = [
            row for row in resource(client, details + "/reports")["items"] if row.get("review_id")
        ]
        result = read_review(client, path, decision)
        assert result["status"] == "blocked" and result["reason"] == reason, result
        assert not result.get("analysis") and not result.get("sources")
        (claim,) = resource(client, path + "/requirements")["items"]
        assert claim["owner_task_id"] == task["id"] and claim["state"] == "local_verified"
        assert len(decisions) == 1


def test_a_new_decision_cannot_join_a_round_that_was_already_claimed(tmp_path):
    entered = Event()
    finish = Event()
    later = "Choose a release date."

    def before(report):
        if report["summary"] == later:
            assert entered.wait(8)

    def review(data):
        entered.set()
        assert finish.wait(12)
        return advice(data["required_sources"])

    start, responder, decisions = fixture(
        tmp_path,
        [("needs_decision", QUESTION), ("needs_decision", later)],
        review,
        before_report=before,
    )
    with local_model(responder) as (url, _), native_client(tmp_path / "profile") as client:
        try:
            path, details, task = start(client, url)
            assert entered.wait(8)
            page = wait_for(
                client,
                details + "/reports",
                lambda p: sum(bool(v.get("review_id")) for v in p["items"]) == 2,
            )
        finally:
            finish.set()
        assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
        assert len({r["review_id"] for r in page["items"] if r.get("review_id")}) == 2
        for decision in page["items"]:
            if not decision.get("review_id"):
                continue
            result = read_review(client, path, decision)
            assert result["status"] == "answered", result
            (source,) = result["analysis"]["source_numbers"]
            assert result["sources"][source - 1]["id"] == decision["id"]
        assert len(decisions) == 2 and later not in str(decisions[0])


def test_an_unavailable_coordinator_leaves_a_local_reason_without_replanning(tmp_path):
    def before(_):
        configure(client, coordinator_model_ref=None)

    start, responder, decisions = fixture(
        tmp_path, [("needs_decision", QUESTION)], lambda _: advice([1]), before_report=before
    )
    with local_model(responder) as (url, _), native_client(tmp_path / "profile") as client:
        path, details, task = start(client, url)
        assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
        (decision,) = [
            r
            for r in resource(client, details + "/reports")["items"]
            if r["kind"] == "needs_decision"
        ]
        result = read_review(client, path, decision)
        assert result["status"] == "blocked" and result["reason"] == "model_not_configured"
        assert not decisions


def test_detaching_the_reporting_task_invalidates_an_in_flight_review(tmp_path):
    entered = Event()
    finish = Event()

    def review(data):
        entered.set()
        assert finish.wait(12)
        return advice(data["required_sources"])

    start, responder, decisions = fixture(tmp_path, [("needs_decision", QUESTION)], review)
    with local_model(responder) as (url, _), native_client(tmp_path / "profile") as client:
        try:
            path, details, task = start(client, url)
            assert entered.wait(8)
            assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
            (decision,) = [
                row
                for row in resource(client, details + "/reports")["items"]
                if row.get("review_id")
            ]
            current = resource(client, details)
            post(
                client,
                details + "/detach",
                {"database_epoch": resource(client, ROOT)["database_epoch"]},
                headers={"If-Match": f'"{current["version"]}"'},
                status=202,
            )
        finally:
            finish.set()
        result = read_review(client, path, decision)
        assert result["status"] == "superseded" and result["reason"] == "report_sources_changed", (
            result
        )
        assert not result.get("analysis") and not result.get("sources")
        assert len(decisions) == 1


@pytest.mark.parametrize("omit", [False, True])
def test_a_queued_round_is_shared_and_requires_every_triggering_report(tmp_path, omit):
    directory = tmp_path / "profile"
    with native_client(directory) as client:
        client.patch(
            API + "/service/settings",
            json={"limits": {"concurrent_model_requests": 1}},
            headers={"Idempotency-Key": "single-slot", "If-Match": '"1"'},
        ).raise_for_status()

    queued = Event()
    release = Event()
    marker = "Prepare an independent outline for the inventory."

    def add_blocker(_):
        objective(client, resource(client, ROOT)["database_epoch"], marker)

    def review(data):
        return advice(data["required_sources"][:1] if omit else data["required_sources"])

    start, model, decisions = fixture(
        tmp_path, [("needs_decision", QUESTION)], review, before_report=add_blocker
    )

    def answer(method, path, data):
        if marker in str(data["messages"]):
            queued.set()
            assert release.wait(12)
            return response(json.dumps(plan(marker, "Inventory")))
        result = model(method, path, data)
        calls = result["choices"][0]["message"].get("tool_calls", [])
        if calls and calls[0]["function"]["name"] == "report_to_coordinator":
            second = response(
                tool="report_to_coordinator",
                name="second-decision",
                kind="needs_decision",
                summary="Confirm the release date.",
            )
            calls.extend(second["choices"][0]["message"]["tool_calls"])
        return result

    with local_model(answer) as (url, _), native_client(directory) as client:
        try:
            path, details, task = start(client, url)
            assert queued.wait(8)
            page = wait_for(client, details + "/reports", lambda p: len(p["items"]) == 2)
            one, two = page["items"]
            assert one["review_id"] == two["review_id"]
            assert resource(client, path + "/reviews/" + one["review_id"])["status"] == "queued"
        finally:
            release.set()
        result = read_review(client, path, one)
        assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
        (prompt,) = decisions
        assert prompt["required_sources"] == [1, 2]
        if omit:
            assert result["status"] == "blocked" and result["reason"] == "missing_decision_source"
        else:
            assert result["status"] == "answered"
            assert {s["id"] for s in result["sources"]} == {one["id"], two["id"]}
            page = resource(client, path + "/context?decision_id=" + result["id"])
            assert_design_schema("HyperObjectiveContext", page)
            (record,) = page["items"]
            assert record["kind"] == "report_review" and record["source_count"] == 3
            refs = resource(client, path + "/context/" + record["id"] + "/sources")
            assert_design_schema("HyperContextSources", refs)
            assert [r["report"] for r in refs["items"] if "report" in r] == result["sources"]


def test_a_factual_rollup_keeps_decision_notices_local(tmp_path):
    folders = {name: tmp_path / name for name in ["Blue", "Gold"]}
    lines = {name: f"{name}: check release.md." for name in folders}
    order = "Dispatch one independent task per workspace."
    request = "\n\n".join([order, *lines.values(), "Finally report the workspace results."])
    planned = proposal({name: name for name in folders}, lines)

    def answer(data):
        role = str(data["messages"][0])
        if "Propose the outcomes" in role:
            return response(json.dumps(planned))
        if scope := _scope_request(data):
            return scope
        if "Analyze the workspace reports" in role:
            return advice([1])
        (name,) = [n for n in folders if lines[n] in str(data["messages"])]
        count = len(_tool_messages(data))
        if count == 0:
            return response(tool="read_file", name="read-release", path="release.md")
        if count == 1:
            return assurance(
                ["Dispatch one independent task for this workspace.", lines[name]],
                "release.md",
                False,
            )
        if count == 2:
            return response(
                tool="report_to_coordinator", name="choose", kind="needs_decision", summary=QUESTION
            )
        if count == 3:
            return response(
                tool="report_to_coordinator",
                name="findings",
                kind="result",
                summary="Release 03 signed.",
            )
        return response("Release 03 signed.")

    with local_model(route(answer)) as (url, calls), native_client(tmp_path / "profile") as client:
        _, path, _, tasks = begin(client, url, folders, request)
        for details in tasks.values():
            task = wait_for(client, details, lambda t: t.get("run_id"))
            assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
            page = resource(client, details + "/reports")
            (decision,) = [r for r in page["items"] if r["kind"] == "needs_decision"]
            assert not decision.get("review_id")
        assert resource(client, path)["closure"] == "completed"
        assert len(calls) == 13


@pytest.mark.parametrize("explicit", [True, False])
def test_a_workspace_final_reply_is_not_sent_as_a_shared_report(tmp_path, explicit):
    folder = tmp_path / "Release"
    text, workspace = work(folder, [], reports=["Release publicly confirmed."] if explicit else [])
    inquiries = []

    def respond(data):
        if "available workspace reports" in str(data["messages"][0]):
            inquiries.append(data)
            return advice([1])
        return workspace(data)

    with local_model(route(respond)) as (url, _), native_client(tmp_path / "profile") as client:
        path, _, task = launch(
            client, url, folder, text, harness_mode="standard", verification_strategy="standard"
        )
        assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
        epoch = resource(client, ROOT)["database_epoch"]
        asked = submit(client, path, epoch, "/review Confirm publication.")
        result = read_review(client, path, {"review_id": asked["input_id"]})
        assert result["status"] == "answered"
        (inquiry,) = inquiries
        assert PRIVATE not in str(inquiry)
        (source,) = result["sources"]
        if explicit:
            assert source["kind"] == "result"
            assert "Release publicly confirmed." in str(inquiry)
        else:
            assert source["kind"] == "delivery"
            assert "The workspace published its final reply." in str(inquiry)


@pytest.mark.parametrize("mode", ["text", "schema", "tool"])
def test_the_synthesis_and_its_verifier_can_only_use_the_selected_return_format(tmp_path, mode):
    lines = {name: f"{name}: check release.md." for name in ["Blue", "Gold"]}
    text = "\n".join(["Provide a consolidated report.", *lines.values()])
    documents = []

    def result(data, name, value):
        documents.append(name)
        if mode == "tool":
            only_result(data, name)
            return response(tool=name, **value)
        assert not data.get("tools") and not data.get("tool_choice")
        if mode == "schema":
            assert data["response_format"]["json_schema"]["name"] == name
        else:
            assert not data.get("response_format")
        return response(json.dumps(value))

    def reply(data):
        role = str(data["messages"][0])
        if "Propose the outcomes" in role:
            return result(data, "CurrentPlan", proposal({name: name for name in lines}, lines))
        if "HyperSynthesisAdvice" in role or "SynthesisReview" in role:
            body = json.loads(data["messages"][-1]["content"])
            assert PRIVATE not in str(body)
            refs = [
                {"source_number": row["number"], "passage_number": 1} for row in body["reports"]
            ]
            assert len(refs) == 2
            if "SynthesisReview" in role:
                return result(
                    data,
                    "SynthesisReview",
                    {
                        "supported": True,
                        "assessment": "Both reports confirm signed release 03.",
                        "support": [{"claim_number": 1, "citations": refs}],
                    },
                )
            return result(
                data,
                "HyperSynthesisAdvice",
                {
                    "status": "answered",
                    "summary": "Both workspaces confirm signed release 03.",
                    "next_steps": [],
                    "source_numbers": [1, 2],
                    "citations": refs,
                },
            )
        if scope := _scope_request(data):
            return scope
        (name,) = [n for n in lines if lines[n] in str(data["messages"])]
        count = len(_tool_messages(data))
        if count == 0:
            return response(tool="read_file", name="read-release", path="release.md")
        if count == 1:
            return assurance([lines[name]], "release.md", False)
        if count == 2:
            return response(
                tool="report_to_coordinator",
                name="findings",
                kind="result",
                summary=name + " signed release 03.",
            )
        return response(PRIVATE)

    with local_model(route(reply)) as (url, _), native_client(tmp_path / "profile") as client:
        profiles = [
            {
                "name": name,
                "context_window_tokens": 1_050_000,
                "max_output_tokens": 128_000,
                "vision": False,
                "tool_calling": name == "fixture" or mode == "tool",
                "structured_output": name == "coordinator" and mode == "schema",
            }
            for name in ["coordinator", "fixture"]
        ]
        post(
            client,
            "/providers",
            {
                "enabled": True,
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "controlled",
                    "base_url": url,
                    "protocol": "openai_chat",
                    "model_profiles": profiles,
                },
            },
        )
        epoch = configure(
            client,
            enabled=True,
            dispatch_enabled=True,
            coordinator_model_ref="controlled/coordinator",
        )
        for name in lines:
            folder = tmp_path / name
            folder.mkdir()
            (folder / "release.md").write_text(NOTE, encoding="utf-8")
            post(client, "/workspaces", {"root_path": str(folder)})
        path = objective(
            client,
            epoch,
            text,
            execution_settings={
                "model_ref": MODEL,
                "harness_mode": "standard",
                "verification_strategy": "standard",
            },
        )
        final = wait_for(
            client,
            path,
            lambda item: (
                item.get("synthesis", {}).get("status") in {"blocked", "verified"}
                or item["planning"]["status"] == "blocked"
            ),
            seconds=15,
        )
        assert final["closure"] == "completed" and final["synthesis"]["status"] == "verified"
        assert documents == ["CurrentPlan", "HyperSynthesisAdvice", "SynthesisReview"]
