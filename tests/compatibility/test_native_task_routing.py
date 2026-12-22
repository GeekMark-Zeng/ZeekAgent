"""The Studio auto send path routes settled work under a real, local provider protocol."""

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_runtime import FINAL, messages, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires the native service executable."
)


def relation_payload(body):
    messages = body["messages"]
    if "DevelopmentRouting" not in str(messages[0]):
        return None
    return json.loads(messages[-1]["content"])


def classify(payload, kind, confidence=0.96, **extra):
    return response(
        json.dumps(
            {
                "relation": kind,
                "development_id": payload["candidates"][0]["id"] if kind == "continue" else None,
                "confidence": confidence,
                "reason": "The requested work concerns this outcome.",
                **extra,
            }
        )
    )


def initial(client, endpoint):
    provider(client, endpoint)
    first = begin(client, "Build a station report.")
    run = resource(client, run_path(first), FINAL)
    assert run["status"] == "succeeded", run
    assert run["development_id"]
    resource(client, f"/jobs/{first['title_job_id']}", FINAL)
    return "/sessions/" + first["session"]["id"], first, run


def send(client, path, text, key=None, status=202, **options):
    return post(
        client,
        path + "/turns",
        {"input": {"content_blocks": [{"type": "text", "text": text}]}, **options},
        key=key,
        status=status,
    )


def test_auto_followup_reopens_the_original_development_and_is_idempotent(tmp_path):
    decisions = []

    def respond(body):
        relation = relation_payload(body)
        if relation:
            decisions.append(relation)
            return classify(relation, "continue")
        return response("Implemented the report.")

    with (
        local_model(route(respond)) as (endpoint, _),
        native_client(tmp_path / "profile") as client,
    ):
        path, first, run = initial(client, endpoint)
        original = resource(client, path + "/developments")["items"]
        assert original[0]["status"] == "completed"
        text = "Correct the station report count."
        accepted = send(client, path, text, key="follow")
        assert send(client, path, text, key="follow") == accepted
        done = resource(client, "/runs/" + accepted["run_id"], FINAL)
        assert done["status"] == "succeeded", done
        assert done["development_id"] == run["development_id"]
        assert done["harness_mode"] == run["harness_mode"]
        assert [entry["request"] for entry in decisions] == [text]
        assert decisions[0]["candidates"][0]["id"] == run["development_id"]
        after = resource(client, path + "/developments")["items"]
        assert len(after) == 1 and after[0]["execution_epoch"] == original[0]["execution_epoch"] + 1
        assert len([m for m in messages(client, first) if m["role"] == "user"]) == 2


def test_independent_work_gets_a_new_development_and_the_current_draft_harness(tmp_path):
    decisions = []

    def respond(body):
        relation = relation_payload(body)
        if relation:
            decisions.append(relation)
            return classify(relation, "new", confidence=0.20)
        return response("Done.")

    with local_model(route(respond)) as (endpoint, _), native_client(tmp_path / "native") as client:
        path, _, first = initial(client, endpoint)
        new = send(
            client,
            path,
            "Create a contacts index.",
            development_action="auto",
            harness_mode="standard",
        )
        second = resource(client, "/runs/" + new["run_id"], FINAL)
        assert second["status"] == "succeeded", second
        assert second["development_id"] != first["development_id"]
        assert second["harness_mode"] == "standard"
        assert len(decisions) == 1
        assert len(resource(client, path + "/developments")["items"]) == 2


def test_ambiguous_relationship_never_submits_a_turn_or_reclassifies_an_explicit_choice(tmp_path):
    decisions = []

    def respond(body):
        relation = relation_payload(body)
        if relation:
            decisions.append(relation)
            return classify(relation, "continue", confidence=0.19)
        return response("Done.")

    with local_model(route(respond)) as (endpoint, _), native_client(tmp_path / "native") as client:
        path, first, run = initial(client, endpoint)
        before = messages(client, first)
        rejected = send(client, path, "Adjust that section.", key="ambiguous", status=409)
        details = rejected["error"]["details"]
        assert details["development_choice_required"] is True
        assert details["routing_confidence"] == 0.19
        assert details["development_ids"] == [run["development_id"]]
        assert messages(client, first) == before
        chosen = send(
            client,
            path,
            "Adjust that section.",
            development_action="continue",
            development_id=run["development_id"],
        )
        assert (
            resource(client, "/runs/" + chosen["run_id"], FINAL)["development_id"]
            == run["development_id"]
        )
        assert len(decisions) == 1


@pytest.mark.parametrize("problem", ["unknown-id", "new-with-id", "unauthorized"])
def test_an_invalid_relation_does_not_prompt_the_user_to_guess_the_task(tmp_path, problem):
    def respond(body):
        relation = relation_payload(body)
        if not relation:
            return response("Ready.")
        if problem == "unauthorized":
            return 401, b'{"error":"private provider detail"}', "application/json"
        return classify(
            relation,
            "new" if problem == "new-with-id" else "continue",
            development_id="private provider detail",
        )

    with local_model(route(respond)) as (endpoint, _), native_client(tmp_path / "native") as client:
        path, first, _ = initial(client, endpoint)
        before = messages(client, first)
        rejected = send(client, path, "Review that station.", status=503)
        error = rejected["error"]
        assert "private provider detail" not in str(error)
        assert error["details"]["phase"] == "task_routing"
        assert error["details"]["turn_submitted"] is False
        assert "development_choice_required" not in error["details"]
        if problem == "unauthorized":
            assert error["retryable"] is False
        else:
            assert error["details"]["reason"] == "invalid_task_relation"
        assert messages(client, first) == before


def test_concurrent_same_key_is_one_relationship_and_one_turn(tmp_path):
    started, release = threading.Event(), threading.Event()
    decisions = []

    def respond(body):
        relation = relation_payload(body)
        if relation:
            decisions.append(relation)
            started.set()
            assert release.wait(6)
            return classify(relation, "continue")
        return response("Ready.")

    with local_model(route(respond)) as (endpoint, _), native_client(tmp_path / "native") as client:
        path, first, _ = initial(client, endpoint)
        with ThreadPoolExecutor(max_workers=2) as executor:
            request = [client, path, "Review my station index.", "same-send"]
            one = executor.submit(send, *request)
            try:
                assert started.wait(5)
                two = executor.submit(send, *request)
            finally:
                release.set()
            first_result, second_result = one.result(), two.result()
        assert first_result == second_result
        assert len(decisions) == 1
        assert resource(client, "/runs/" + first_result["run_id"], FINAL)["status"] == "succeeded"
        assert len([m for m in messages(client, first) if m["role"] == "user"]) == 2


def test_busy_reject_never_calls_the_router_or_inserts_a_message(tmp_path):
    entered, release = threading.Event(), threading.Event()
    submitted = []

    def hold(payload):
        submitted.append(payload)
        entered.set()
        assert release.wait(7)
        return response("Done.")

    with local_model(route(hold)) as (endpoint, _), native_client(tmp_path / "native") as client:
        provider(client, endpoint)
        first = begin(client, "A pending report")
        path = "/sessions/" + first["session"]["id"]
        try:
            assert entered.wait(5)
            error = send(client, path, "Additional work", busy_action="reject", status=409)
            assert error["error"]["code"] == "session_busy"
            assert len(submitted) == 1
            assert "Additional work" not in str(messages(client, first))
        finally:
            release.set()
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"


def test_source_clear_rotates_the_auto_send_history_without_revealing_prior_goals(tmp_path):
    with (
        local_model(route(lambda _: response("Done."))) as (endpoint, calls),
        native_client(tmp_path / "native") as client,
    ):
        path, _, original = initial(client, endpoint)
        observed = resource(client, path + "/context")
        post(
            client,
            path + "/context/clear",
            {"expected_context_version": observed["version"]},
            headers={"If-Match": f'"{observed["version"]}"'},
            status=200,
        )
        prior = len(calls)
        new = send(client, path, "An independent weather question.")
        result = resource(client, "/runs/" + new["run_id"], FINAL)
        assert result["status"] == "succeeded", result
        assert result["development_id"] != original["development_id"]
        assert len(calls) == prior + 1
        assert "Build a station report" not in str(calls[prior:])


def test_an_older_goal_and_its_original_evidence_can_outrank_recent_unrelated_tasks(tmp_path):
    requested = "Aurora Transit \u661f\u6e2f\u5de1\u68c0\u53f0"
    decisions = []

    def respond(body):
        relation = relation_payload(body)
        if relation:
            decisions.append(relation)
            return classify(relation, "continue")
        return response("Done.")

    with local_model(route(respond)) as (endpoint, _), native_client(tmp_path / "native") as client:
        provider(client, endpoint)
        first = begin(client, "Build " + requested)
        older = resource(client, run_path(first), FINAL)
        path = "/sessions/" + first["session"]["id"]
        for index in range(13):
            other = send(
                client, path, f"Explain unrelated subject {index}.", development_action="new"
            )
            assert resource(client, "/runs/" + other["run_id"], FINAL)["status"] == "succeeded"
        result = send(client, path, "Adjust " + requested)
        final = resource(client, "/runs/" + result["run_id"], FINAL)
        assert final["development_id"] == older["development_id"]
        (decision,) = decisions
        assert len(decision["candidates"]) == 12
        assert len(decision["recent_conversation"]) == 4
        assert decision["history_search"]["searched_goals"] == 14
        (hit,) = decision["history_search"]["local_matches"][older["development_id"]]
        assert hit["text"] == "Build " + requested


def test_a_new_user_turn_while_routing_invalidates_the_old_decision(tmp_path):
    started, release = threading.Event(), threading.Event()

    def respond(body):
        relation = relation_payload(body)
        if relation:
            started.set()
            assert release.wait(7)
            return classify(relation, "continue")
        return response("Ready.")

    with local_model(route(respond)) as (endpoint, _), native_client(tmp_path / "native") as client:
        path, first, _ = initial(client, endpoint)
        with ThreadPoolExecutor(max_workers=1) as executor:
            pending = executor.submit(send, client, path, "Review old numbers.", status=409)
            try:
                assert started.wait(5)
                new = send(client, path, "Separate request.", development_action="new")
                assert resource(client, "/runs/" + new["run_id"], FINAL)["status"] == "succeeded"
            finally:
                release.set()
            error = pending.result()["error"]
        assert error["details"]["reason"] == "routing_changed"
        history = str(messages(client, first))
        assert "Separate request" in history and "Review old numbers" not in history


def fork(client, path):
    from tests.compatibility.native_service import wait_job

    history = resource(client, path + "/messages")["items"]
    anchor = next(
        m for m in reversed(history) if m["role"] == "assistant" and m["status"] == "completed"
    )
    plan = post(
        client,
        path + "/fork-previews",
        {"message_id": anchor["id"], "expected_message_version": anchor["version"]},
    )
    accepted = post(
        client,
        path + "/forks",
        {"preview_id": plan["id"], "history_prefix_hash": plan["history_prefix_hash"]},
        status=202,
    )
    assert wait_job(client, accepted)["status"] == "succeeded"
    return accepted["links"]["session"].removeprefix(API)


@pytest.mark.parametrize("action", ["auto", "new", "fork", "nested-fork"])
def test_completed_assignment_history_is_not_routed_to_an_unrelated_provider(tmp_path, action):
    from tests.compatibility.test_native_coordination import dispatch_case
    from tests.compatibility.test_native_task_controls import open_signed_review

    folder = tmp_path / "isolated"
    folder.mkdir()
    text, _, exchange = dispatch_case(folder)
    with (
        local_model(route(exchange)) as (endpoint, _),
        local_model(route(lambda _: response("Unauthorized"))) as (other, forbidden),
        native_client(tmp_path / "native") as client,
    ):
        _, _, _, task = open_signed_review(client, endpoint, folder, text)
        assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
        restricted_history(client, task["session_id"], other, forbidden, action, "policy.md")


@pytest.mark.parametrize("action", ["new", "fork"])
def test_an_adopted_live_assignment_keeps_its_source_restriction_on_completion(tmp_path, action):
    from tests.compatibility.test_native_adoption import Case

    case = Case(tmp_path / "inventory", live=True)
    with (
        local_model(route(case.reply)) as (endpoint, _),
        local_model(route(lambda _: response("Unauthorized"))) as (other, forbidden),
        native_client(tmp_path / "native") as client,
    ):
        try:
            epoch = case.start(client, endpoint)
            case.send(client, epoch)
            path = case.select(client, epoch)
        finally:
            case.release.set()
        task = resource(client, path)
        result = resource(client, run_path(case.private), FINAL)
        assert result["status"] == "succeeded", result
        assert result["execution_limit"]["work_item_id"] == task["id"]
        restricted_history(
            client, result["session_id"], other, forbidden, action, "verify the inventory rules."
        )


def restricted_history(client, session_id, other, forbidden, action, marker):
    post(
        client,
        "/providers",
        {
            "definition": {
                "name": "other",
                "protocol": "openai_chat",
                "base_url": other,
                "model_profiles": [
                    {
                        "name": "fixture",
                        "context_window_tokens": 1050000,
                        "max_output_tokens": 128000,
                        "vision": False,
                        "tool_calling": True,
                        "structured_output": False,
                    }
                ],
            },
            "enabled": True,
            "write_scope": {"scope": "user"},
        },
    )
    path = "/sessions/" + session_id
    if action in {"fork", "nested-fork"}:
        path = fork(client, path)
        if action == "nested-fork":
            path = fork(client, path)
        assert marker in str(resource(client, path + "/messages"))
        action = "new"
    response_body = client.post(
        API + path + "/turns",
        headers={"Idempotency-Key": "other-model"},
        json={
            "input": {"content_blocks": [{"type": "text", "text": "Summarize that manifest."}]},
            "model_ref": "other/fixture",
            "development_action": action,
        },
    )
    if response_body.status_code == 202:
        resource(client, "/runs/" + response_body.json()["run_id"], FINAL)
    assert not forbidden, (
        "unauthorized provider calls",
        len(forbidden),
        marker in str(forbidden),
    )
    assert response_body.status_code == 403, response_body.json()
    assert response_body.json()["error"]["details"]["reason"] == "required_source_route_denied"


def adopted_session(client, endpoint, case):
    try:
        epoch = case.start(client, endpoint)
        case.send(client, epoch)
        path = case.select(client, epoch)
    finally:
        case.release.set()
    result = resource(client, run_path(case.private), FINAL)
    assert result["status"] == "succeeded", result
    task = resource(client, path)
    assert result["execution_limit"]["work_item_id"] == task["id"]
    return epoch, path, task


def test_detachment_keeps_a_live_adoptions_original_ceiling_and_its_instructions(tmp_path):
    from tests.compatibility.test_native_adoption import Case
    from tests.compatibility.test_native_task_controls import hold

    case = Case(tmp_path / "inventory", live=True)
    with local_model(route(case.reply)) as (url, _), native_client(tmp_path / "native") as client:
        epoch, path, task = adopted_session(client, url, case)
        original = resource(client, run_path(case.private))
        assert original["execution_limit"]["permission_level"] == "workspace_readonly"
        instructions = resource(client, path + "/instructions")["items"]
        hold(client, epoch, task, "detach", status=202)
        after = resource(client, path)
        assert after["management_state"] == "detached"
        assert after["run_permission"] == "workspace_readonly"
        assert resource(client, path + "/instructions")["items"] == instructions
        assert (
            resource(client, run_path(case.private))["execution_limit"]
            == original["execution_limit"]
        )


@pytest.mark.parametrize("stopped", [False, True])
def test_fork_rechecks_source_revocation_even_with_the_exact_same_provider(tmp_path, stopped):
    from tests.compatibility.test_native_adoption import Case
    from tests.compatibility.test_native_coordination import MODEL
    from tests.compatibility.test_native_task_controls import hold

    case = Case(tmp_path / "inventory", live=True)

    def answer(data):
        if data["messages"][-1]["content"] == "Summarize the task.":
            return response("Inventory is public.")
        return case.reply(data)

    with (
        local_model(route(answer)) as (url, requests),
        native_client(tmp_path / "native") as client,
    ):
        epoch, _, task = adopted_session(client, url, case)
        path = fork(client, "/sessions/" + task["session_id"])
        if stopped:
            hold(client, epoch, task, "stop", status=202)
        count = len(requests)
        ack = send(
            client,
            path,
            "Summarize the task.",
            status=403 if stopped else 202,
            model_ref=MODEL,
            development_action="new",
        )
        if stopped:
            assert ack["error"]["details"]["reason"] == "required_source_route_denied"
            assert len(requests) == count
        else:
            assert resource(client, "/runs/" + ack["run_id"], FINAL)["status"] == "succeeded"
            assert len(requests) > count
