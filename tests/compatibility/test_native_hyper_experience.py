"""Personal coordination lessons come only from an authorized, published report."""

import json
import os
import secrets
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import API, local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import (
    ROOT,
    launch,
    objective,
    plan,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires the native service."
)

LESSON = "Always check the signed manifest before releasing cargo."
QUOTE = "the signed manifest"
REPORT = "The receiving team completed the inspection. " * 8 + "Keep " + QUOTE + "."
PRIVATE = "Private working note for the current session only."
JOB_PATH = "/memory-extraction-jobs"


def configure(client, enabled, **overrides):
    settings = client.get(API + "/service/settings").raise_for_status()
    changed = client.patch(
        API + "/service/settings",
        json={"memory": {"automatic_extraction": enabled, **overrides}},
        headers={"If-Match": settings.headers["etag"], "Idempotency-Key": secrets.token_hex(8)},
    )
    changed.raise_for_status()
    assert changed.json()["memory"]["automatic_extraction"] is enabled


def work(folder, sent, *, reports=(REPORT,), extract=None):
    folder.mkdir()
    (folder / "release.txt").write_text("Release 01 accepted. " + PRIVATE, encoding="utf-8")
    text = f'Inspect the release note in "{folder}".'
    steps = iter(["read", "submit", *range(len(reports)), "answer"])

    def reply(data):
        tools = {v["function"]["name"] for v in data.get("tools", [])}
        if "Infer reusable coordination lessons" in str(data["messages"][0]):
            sent.append(data["messages"])
            lessons = extract() if extract else [{"content": LESSON, "quote": QUOTE}]
            return response(json.dumps({"lessons": lessons}))
        if "Propose the outcomes" in str(data["messages"]):
            selected = (
                text
                if "Inspect the release note" in str(data["messages"])
                else "Identify the signed manifest for cargo."
            )
            return response(json.dumps(plan(selected, folder)))
        if "resolve_task_scope" in tools:
            return response(
                tool="resolve_task_scope",
                name="decide",
                action="keep",
                evidence="",
                write_scope=None,
                release_ids=[],
                question="",
                reason="Read release notes.",
            )
        step = next(steps)
        if step == "read":
            return response(tool="read_file", name="read", path="release.txt")
        if step == "submit":
            return response(
                tool="submit_verification",
                name="submit",
                status="passed",
                summary="Inspected a release note.",
                findings=[],
                affected_paths=[],
                dependency_paths=["release.txt"],
                process_ids=[],
                acceptance_items=[
                    {
                        "requirement": text,
                        "status": "passed",
                        "evidence_kind": "inspection",
                        "evidence": "Inspected the changed content and supporting source.",
                        "dependency_paths": ["release.txt"],
                        "process_ids": [],
                    }
                ],
            )
        if step == "answer":
            return response(PRIVATE)
        return response(
            tool="report_to_coordinator",
            name=f"result-{step}",
            kind="result",
            summary=reports[step],
        )

    return text, reply


def finish(client, endpoint, folder, text):
    path, details, task = launch(
        client, endpoint, folder, text, harness_mode="standard", verification_strategy="standard"
    )
    run = resource(client, "/runs/" + task["run_id"], FINAL)
    assert run["status"] == "succeeded", run.get("reason")
    assert resource(client, path)["closure"] == "completed"
    return details


def experiences(client):
    return [job for job in resource(client, JOB_PATH)["items"] if job["kind"] == "hyper_experience"]


def finished_job(client):
    page = wait_for(
        client,
        JOB_PATH,
        lambda p: any(
            item["kind"] == "hyper_experience" and item["status"] not in {"running", "queued"}
            for item in p["items"]
        ),
    )
    (job,) = [item for item in page["items"] if item["kind"] == "hyper_experience"]
    assert_design_schema("Job", job)
    assert job["status"] == "succeeded", job
    assert_design_schema("HyperExperienceJobResult", job["result"])
    return job["result"]


def decide(client, memory, action, epoch):
    return post(
        client,
        ROOT + f"/memories/{memory['id']}/{action}",
        {"database_epoch": epoch},
        status=200,
        headers={"If-Match": f'"{memory["version"]}"'},
    )


def test_only_latest_published_report_can_propose_a_lesson(tmp_path):
    folder = tmp_path / "Cargo"
    sent = []
    obsolete = "Outdated cargo notice."
    text, exchange = work(folder, sent, reports=(obsolete, REPORT))
    with (
        local_model(route(exchange)) as (endpoint, _),
        native_client(tmp_path / "profile") as client,
    ):
        configure(client, True)
        details = finish(client, endpoint, folder, text)
        job = finished_job(client)
        assert job["proposed"] == 1 and job["usage"]["total_tokens"] == 25
        assert len(sent) == 1 and REPORT in str(sent)
        for private in [PRIVATE, obsolete, str(folder)]:
            assert private not in str(sent)
        (memory,) = resource(client, ROOT + "/memories")["items"]
        assert_design_schema("CoordinationMemory", memory)
        assert memory["content"] == LESSON and memory["source_available"]
        basis = memory["basis"]
        assert basis["strength"] == "inferred_experience"
        assert REPORT[basis["start_offset"] : basis["end_offset"]] == QUOTE
        assert basis["end_offset"] > len(text)
        reports = resource(client, details + "/reports")["items"]
        (original,) = [r for r in reports if r["summary"] == REPORT]
        assert basis["report"]["id"] == original["id"] == job["report_id"]
        assert basis["report"]["digest"] == original["digest"]
        assert resource(client, "/memories")["items"] == []


@pytest.mark.parametrize("enabled,reports", [(False, (REPORT,)), (True, ())])
def test_no_optional_job_without_explicit_report_and_enabled_extraction(tmp_path, enabled, reports):
    folder = tmp_path / "Cargo"
    sent = []
    text, exchange = work(folder, sent, reports=reports)
    with (
        local_model(route(exchange)) as (endpoint, _),
        native_client(tmp_path / "profile") as client,
    ):
        configure(client, enabled)
        finish(client, endpoint, folder, text)
        assert experiences(client) == [] and not sent
        assert resource(client, ROOT + "/memories")["items"] == []


@pytest.mark.parametrize("case", ["foreign", "overlap", "invalid_mixture", "invalid_fields"])
def test_a_bad_lesson_rejects_the_whole_draft_and_preserves_metering(tmp_path, case):
    folder = tmp_path / "Cargo"
    sent = []
    valid = {"content": LESSON, "quote": QUOTE}
    invalid = {"content": "Not grounded.", "quote": "aa" if case == "overlap" else PRIVATE}
    offered = {
        "foreign": [invalid],
        "overlap": [invalid],
        "invalid_mixture": [valid, invalid],
        "invalid_fields": [{**valid, "confirmed": True}],
    }
    text, exchange = work(folder, sent, reports=(REPORT + " aaa",), extract=lambda: offered[case])
    with (
        local_model(route(exchange)) as (endpoint, _),
        native_client(tmp_path / "profile") as client,
    ):
        configure(client, True)
        finish(client, endpoint, folder, text)
        result = finished_job(client)
        assert result["proposed"] == 0 and result["reason"] == "invalid_request"
        assert result["usage"]["total_tokens"] == 25 and len(sent) == 1
        assert resource(client, ROOT + "/memories")["items"] == []


@pytest.mark.parametrize("case", ["disabled", "detached", "archived"])
def test_a_revocation_during_extraction_blocks_publication(tmp_path, case):
    from tests.compatibility.test_native_handoffs import archive
    from tests.compatibility.test_native_task_controls import hold

    folder = tmp_path / "Cargo"
    received, release = Event(), Event()
    sent = []

    def delayed():
        received.set()
        assert release.wait(8)
        return [{"content": LESSON, "quote": QUOTE}]

    text, exchange = work(folder, sent, extract=delayed)
    with (
        local_model(route(exchange)) as (endpoint, _),
        native_client(tmp_path / "profile") as client,
    ):
        configure(client, True)
        try:
            details = finish(client, endpoint, folder, text)
            assert received.wait(5)
            task = resource(client, details)
            if case == "disabled":
                configure(client, False)
            elif case == "detached":
                hold(client, resource(client, ROOT)["database_epoch"], task, "detach", status=202)
            else:
                archive(client, "/workspaces/" + task["workspace_id"])
        finally:
            release.set()
        result = finished_job(client)
        assert result["proposed"] == 0
        expected = "permission_denied" if case == "disabled" else "experience_source_changed"
        assert result["reason"] == expected
        assert result["usage"]["total_tokens"] == 25 and len(sent) == 1
        assert resource(client, ROOT + "/memories")["items"] == []


def test_a_confirmed_lesson_needs_a_live_origin_for_each_new_plan(tmp_path):
    from tests.compatibility.test_native_coordination import configure as control
    from tests.compatibility.test_native_task_controls import hold

    folder = tmp_path / "Cargo"
    sent = []
    text, exchange = work(folder, sent)
    with (
        local_model(route(exchange)) as (endpoint, calls),
        native_client(tmp_path / "profile") as client,
    ):
        configure(client, True)
        details = finish(client, endpoint, folder, text)
        assert finished_job(client)["proposed"] == 1
        epoch = control(client, dispatch_enabled=False)
        (memory,) = resource(client, ROOT + "/memories")["items"]
        direct = ROOT + "/memories/" + memory["id"]

        def next_plan():
            count = len(calls)
            path = objective(client, epoch, "Identify the signed manifest for cargo.")
            wait_plan(client, path)
            assert len(calls) == count + 1
            return str(calls[-1][2]["messages"])

        assert LESSON not in next_plan()
        confirm = decide(client, memory, "confirm", epoch)
        confirmed = resource(client, direct)
        assert confirm["version"] == 2 and confirmed["basis"]["strength"] == "confirmed_experience"
        assert LESSON in next_plan()
        hold(client, epoch, resource(client, details), "detach", status=202)
        assert not resource(client, direct)["source_available"]
        assert LESSON not in next_plan()
        decide(client, confirmed, "forget", epoch)
        assert client.get(API + direct).status_code == 404
        assert len(sent) == 1


def install_profiles(client, name, endpoint, *, include_worker):
    profiles = [
        {
            "name": "compact",
            "context_window_tokens": 2048,
            "max_output_tokens": 128,
            "vision": False,
            "tool_calling": False,
            "structured_output": False,
        }
    ]
    if include_worker:
        profiles.append(
            {
                "name": "fixture",
                "context_window_tokens": 1_050_000,
                "max_output_tokens": 128_000,
                "vision": False,
                "tool_calling": True,
                "structured_output": False,
            }
        )
    post(
        client,
        "/providers",
        {
            "definition": {
                "name": name,
                "protocol": "openai_chat",
                "base_url": endpoint,
                "model_profiles": profiles,
            },
            "enabled": True,
            "write_scope": {"scope": "user"},
        },
    )


def test_an_extractor_outside_both_original_routes_receives_no_report(tmp_path):
    folder = tmp_path / "Cargo"
    sent = []
    text, exchange = work(folder, sent)
    with (
        local_model(route(exchange)) as (endpoint, _),
        local_model(lambda *_: response("{}")) as (other, attempts),
        native_client(tmp_path / "profile") as client,
    ):
        install_profiles(client, "alternative", other, include_worker=False)
        configure(client, True, extraction_model_ref="alternative/compact")
        finish(client, endpoint, folder, text)
        result = finished_job(client)
        assert result["proposed"] == 0 and result["reason"] == "permission_denied"
        assert not attempts and not sent
        assert not resource(client, ROOT + "/memories")["items"]


def test_compact_extractor_reads_every_character_and_cites_the_final_passage(tmp_path):
    from tests.compatibility.test_native_coordination import MODEL
    from tests.compatibility.test_native_coordination import configure as control

    folder = tmp_path / "Cargo"
    parts = []
    report = "R\u00e9ception \u2713. " * 220 + "Keep " + QUOTE + "."
    text, exchange = work(folder, [], reports=(report,))

    def serve(method, path, data):
        if data["model"] != "compact":
            return route(exchange)(method, path, data)
        assert method == "POST" and path == "/v1/chat/completions"
        assert data["max_completion_tokens"] == 128
        assert "Infer reusable coordination lessons" in str(data["messages"][0])
        parts.append(data["messages"][1]["content"])
        facts = [{"content": LESSON, "quote": QUOTE}] if QUOTE in parts[-1] else []
        return response(json.dumps({"lessons": facts}))

    with local_model(serve) as (endpoint, _), native_client(tmp_path / "profile") as client:
        install_profiles(client, "controlled", endpoint, include_worker=True)
        configure(client, True, extraction_model_ref="controlled/compact")
        epoch = control(client, enabled=True, dispatch_enabled=True, coordinator_model_ref=MODEL)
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
        wait_for(client, path, lambda value: value["closure"] == "completed")
        result = finished_job(client)
        assert result["proposed"] == 1 and result["usage"]["total_tokens"] == 25 * len(parts)
        assert len(parts) > 1 and "".join(parts) == report
        (memory,) = resource(client, ROOT + "/memories")["items"]
        basis = memory["basis"]
        assert report[basis["start_offset"] : basis["end_offset"]] == QUOTE


def test_interrupted_report_inference_requires_reconciliation_without_reissue(tmp_path):
    class Interrupted(Exception):
        pass

    folder = tmp_path / "Cargo"
    profile = tmp_path / "profile"
    received, release = Event(), Event()
    sent = []

    def delayed():
        received.set()
        assert release.wait(10)
        return [{"content": LESSON, "quote": QUOTE}]

    text, exchange = work(folder, sent, extract=delayed)
    with local_model(route(exchange)) as (endpoint, _):
        try:
            # Exiting this exact fixture exceptionally terminates its own child
            # while the request is outstanding. No user process is addressed.
            with pytest.raises(Interrupted), native_client(profile) as client:
                configure(client, True)
                finish(client, endpoint, folder, text)
                assert received.wait(5)
                (previous,) = experiences(client)
                assert previous["status"] == "running"
                raise Interrupted
        finally:
            release.set()
        with native_client(profile) as recovered:
            (job,) = experiences(recovered)
            assert job["id"] == previous["id"] and job["status"] == "recovery_required"
            assert not resource(recovered, ROOT + "/memories")["items"]
            assert len(sent) == 1


def test_an_unconfirmed_lesson_is_not_reproposed_after_forgetting_it(tmp_path):
    from tests.compatibility.test_native_coordination import MODEL

    folder = tmp_path / "Cargo"
    sent = []
    text, current = work(folder, sent)
    with (
        local_model(route(lambda data: current(data))) as (endpoint, _),
        native_client(tmp_path / "profile") as client,
    ):
        configure(client, True)
        details = finish(client, endpoint, folder, text)
        first = finished_job(client)
        assert first["proposed"] == 1
        (memory,) = resource(client, ROOT + "/memories")["items"]
        epoch = resource(client, ROOT)["database_epoch"]
        decide(client, memory, "forget", epoch)
        another = tmp_path / "Harbor"
        instruction, current = work(another, sent)
        post(client, "/workspaces", {"root_path": str(another)})
        path = objective(
            client,
            epoch,
            instruction,
            execution_settings={
                "model_ref": MODEL,
                "harness_mode": "standard",
                "verification_strategy": "standard",
            },
        )
        wait_for(client, path, lambda goal: goal["closure"] == "completed")
        wait_for(
            client,
            JOB_PATH,
            lambda p: (
                len(p["items"]) == 2 and all(item["status"] == "succeeded" for item in p["items"])
            ),
        )
        page = resource(client, JOB_PATH + "?limit=1")
        (prior,) = page["items"]
        (recent,) = resource(client, JOB_PATH + "?cursor=" + page["next_cursor"])["items"]
        assert prior["result"] == first and prior["id"] != recent["id"]
        assert recent["result"]["proposed"] == 0 and len(sent) == 2
        assert resource(client, ROOT + "/memories")["items"] == []
        session = resource(client, details)["session_id"]
        assert resource(client, JOB_PATH + "?session_id=" + session)["items"] == []


def test_renaming_a_workspace_preserves_the_report_identity_on_reopen(tmp_path):
    folder = tmp_path / "Cargo"
    profile = tmp_path / "profile"
    sent = []
    text, exchange = work(folder, sent)
    with local_model(route(exchange)) as (endpoint, _):
        with native_client(profile) as client:
            configure(client, True)
            finish(client, endpoint, folder, text)
            job = finished_job(client)
            (memory,) = resource(client, ROOT + "/memories")["items"]
            origin = memory["basis"]["report"]
            path = API + "/workspaces/" + origin["workspace_id"]
            client.patch(
                path,
                json={"name": "Ferry operations"},
                headers={"If-Match": client.get(path).headers["etag"]},
            ).raise_for_status()
        with native_client(profile) as reopened:
            old = resource(reopened, ROOT + "/memories/" + memory["id"])
            assert old["source_available"] and old["basis"]["report"] == {
                **origin,
                "workspace_name": "Ferry operations",
            }
            assert finished_job(reopened) == job and len(sent) == 1


def test_active_policy_must_still_allow_the_report_when_the_user_confirms_it(tmp_path):
    folder = tmp_path / "Cargo"
    sent = []
    text, exchange = work(folder, sent)
    with (
        local_model(route(exchange)) as (endpoint, _),
        native_client(tmp_path / "profile") as client,
    ):
        configure(client, True)
        finish(client, endpoint, folder, text)
        assert finished_job(client)["proposed"] == 1
        (memory,) = resource(client, ROOT + "/memories")["items"]
        direct = ROOT + "/memories/" + memory["id"]
        configure(client, False)
        assert not resource(client, direct)["source_available"]
        post(
            client,
            direct + "/confirm",
            {"database_epoch": resource(client, ROOT)["database_epoch"]},
            headers={"If-Match": '"1"'},
            status=409,
        )
        assert resource(client, direct)["version"] == 1 and len(sent) == 1


def test_reading_a_designated_handoff_never_grants_cross_objective_extraction(tmp_path):
    from tests.compatibility.test_native_handoffs import exchange_fixture, handoff_model, workspaces

    with native_client(tmp_path / "profile") as client:
        configure(client, True)
        producer, recipient, rule = workspaces(client, tmp_path)
        traces = []
        sent = []
        original, handle = handoff_model((producer, recipient), traces)
        reported = False

        def reply(data):
            nonlocal reported
            if "Infer reusable coordination lessons" in str(data["messages"][0]):
                sent.append(True)
                return response(json.dumps({"lessons": []}))
            action = handle(data)
            if (
                not reported
                and action["choices"][0]["message"]["content"] == "Compared the signed release."
            ):
                reported = True
                return response(
                    tool="report_to_coordinator", name="restricted", kind="result", summary=REPORT
                )
            return action

        with local_model(route(reply)) as (endpoint, _):
            goal, _, _, sink = exchange_fixture(tmp_path, client, endpoint, rule, original)
            wait_for(client, goal, lambda value: value["closure"] == "completed")
            assert (
                reported and resource(client, sink + "/dependencies")["items"][0]["state"] == "read"
            )
            result = finished_job(client)
            assert result["proposed"] == 0 and not sent
            assert not resource(client, ROOT + "/memories")["items"]


def test_first_conversation_delegation_binds_the_confirmable_report_to_its_actual_turn(tmp_path):
    from tests.compatibility.test_native_coordination import MODEL, install
    from tests.compatibility.test_native_dialogue import resolved_order, say

    folder = tmp_path / "Cargo"
    sent = []
    text, exchange = work(folder, sent)

    def reply(data):
        if "You are HyperAgent" in str(data["messages"][0]):
            return response(
                json.dumps(
                    {
                        "decision": {
                            "kind": "delegate",
                            "destination": "new",
                            "authorization": text,
                            "plan": plan(text, folder),
                        }
                    }
                )
            )
        return exchange(data)

    with local_model(route(reply)) as (endpoint, _), native_client(tmp_path / "profile") as client:
        configure(client, True)
        epoch = install(client, endpoint, dispatch=True)
        post(client, "/workspaces", {"root_path": str(folder)})
        turn = say(
            client,
            epoch,
            text,
            preferences={
                "model_ref": MODEL,
                "harness_mode": "standard",
                "verification_strategy": "standard",
            },
        )
        order = resolved_order(client, turn)
        result = finished_job(client)
        assert result["proposed"] == 1 and len(sent) == 1
        (candidate,) = resource(client, ROOT + "/memories")["items"]
        assert candidate["basis"]["objective_id"] == turn["objective_id"]
        assert candidate["basis"]["report"]["task_id"] == order["id"]
        assert candidate["basis"]["input_id"] == turn["input_id"]
