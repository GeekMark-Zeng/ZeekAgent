"""Native manual compaction is a separate, authenticated projection, never a history edit."""

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.api.contracts import assert_design_schema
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

SUMMARY = {
    "narrative": "Chose a distinct station identifier.",
    "facts": [{"action": "read notes", "result": "no write"}],
    "constraints": ["Stay read-only"],
    "open_tasks": ["Check threshold"],
}


def summary_call(payload):
    return "Summarize the quoted historical" in str(payload["messages"][0]["content"])


def exchange(payload):
    if summary_call(payload):
        reply = response(json.dumps(SUMMARY))
        del reply["usage"]
        return reply
    return response("Confirmed.")


def follow(client, path, text):
    turn = post(
        client,
        path + "/turns",
        {
            "input": {"content_blocks": [{"type": "text", "text": text}]},
            "development_action": "new",
        },
        status=202,
    )
    run = resource(client, "/runs/" + turn["run_id"], FINAL)
    assert run["status"] == "succeeded", run


def prepare(client, endpoint):
    provider(client, endpoint)
    first = begin(client, "Original station question")
    assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
    resource(client, f"/jobs/{first['title_job_id']}", FINAL)
    path = "/sessions/" + first["session"]["id"]
    follow(client, path, "Recent report")
    return path, first, resource(client, path + "/context")


def compress(client, path, observed, preview=None, key=None, status=200):
    version = observed["version"]
    body = {"expected_context_version": version, "action": "preview"}
    if preview:
        body.update(action="apply", preview_id=preview["id"])
    result = post(
        client,
        path + "/context/compressions",
        body,
        key=key,
        headers={"If-Match": f'"{version}"'},
        status=status,
    )
    if status == 200:
        assert_design_schema("CompressionResult", result)
    return result


def test_preview_and_apply_survive_restart_and_preserve_exact_history(tmp_path):
    directory = tmp_path / "native"
    with local_model(route(exchange)) as (endpoint, calls):
        with native_client(directory) as client:
            path, first, observed = prepare(client, endpoint)
            before = messages(client, first)
            answer = compress(client, path, observed, key="preview")
            preview = answer["preview"]
            assert preview["source_message_ids"] == [m["id"] for m in before[:2]]
            assert preview["usage"]["source"] == "unavailable"
            assert preview["usage"]["total_tokens"] is None
            assert "Original station question" in str(calls[-1])
            assert "Recent report" not in str(calls[-1])
            assert resource(client, path + "/context") == observed
        with native_client(directory) as client:
            assert compress(client, path, observed, key="preview") == answer
            applied = compress(client, path, observed, preview, key="apply")
            assert applied["context"]["kind"] == "projection"
            assert applied["effective_at"] == "next_turn"
            assert compress(client, path, observed, preview) == applied
            assert resource(client, path + "/context") == observed
            assert messages(client, first) == before
            window = resource(client, path + "/context/window")
            assert_design_schema("SessionContextWindow", window)
            assert any(d["code"] == "context_summary_reused" for d in window["diagnostics"])
            assert sum(summary_call(req) for _, _, req in calls) == 1
            follow(client, path, "After compression")
            projected = calls[-1][2]["messages"]
            assert SUMMARY["narrative"] in str(projected)
            assert "task_history" in str(projected)
            users = str([m for m in projected if m["role"] == "user"])
            assert "Original station question" not in users
            assert "Recent report" in users and "After compression" in users
            observed_next = resource(client, path + "/context")
            assert set(preview["source_message_ids"]) <= set(observed_next["message_ids"])


def clear(client, path, observed):
    return post(
        client,
        path + "/context/clear",
        {"expected_context_version": observed["version"]},
        headers={"If-Match": f'"{observed["version"]}"'},
        status=200,
    )


@pytest.mark.parametrize("change", ["new-turn", "clear"])
def test_preview_rejects_an_obsolete_context(tmp_path, change):
    with (
        local_model(route(exchange)) as (endpoint, calls),
        native_client(tmp_path / "native") as client,
    ):
        path, _, observed = prepare(client, endpoint)
        preview = compress(client, path, observed)["preview"]
        if change == "new-turn":
            follow(client, path, "The next user boundary")
        else:
            clear(client, path, observed)
        failed = compress(client, path, observed, preview, status=412)
        assert failed["error"]["code"] == "version_conflict"
        assert sum(summary_call(req) for _, _, req in calls) == 1


def test_same_model_and_version_do_not_allow_cross_session_apply(tmp_path):
    with (
        local_model(route(exchange)) as (endpoint, calls),
        native_client(tmp_path / "native") as client,
    ):
        path, _, observed = prepare(client, endpoint)
        preview = compress(client, path, observed)["preview"]
        second = begin(client, "Second session")
        assert resource(client, run_path(second), FINAL)["status"] == "succeeded"
        other = "/sessions/" + second["session"]["id"]
        follow(client, other, "Another question")
        assert resource(client, other + "/context")["version"] == observed["version"]
        failed = compress(client, other, observed, preview, status=404)
        assert failed["error"]["code"] == "resource_not_found"
        assert sum(summary_call(req) for _, _, req in calls) == 1


def test_window_projects_final_output_and_respects_clear_without_model_usage(tmp_path):
    def reply(_):
        return response("Retained result. " * 500)

    with (
        local_model(route(reply)) as (endpoint, calls),
        native_client(tmp_path / "native") as client,
    ):
        provider(client, endpoint)
        first = begin(client, "Window question")
        path = "/sessions/" + first["session"]["id"]
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
        resource(client, f"/jobs/{first['title_job_id']}", FINAL)
        count = len(calls)
        before = messages(client, first)
        current = resource(client, path + "/context")
        measured = resource(client, path + "/context/window")
        assert_design_schema("SessionContextWindow", measured)
        assert measured["conversation_tokens"] > 1000
        assert measured["estimated_input_tokens"] > current["estimated_input_tokens"] + 1000
        assert "usage" not in measured
        limit = measured["context_window_tokens"] - measured["output_reserve_tokens"]
        assert measured["input_capacity_tokens"] == limit
        adjusted = limit - measured["error_margin_tokens"]
        assert measured["remaining_tokens"] == max(0, adjusted - measured["estimated_input_tokens"])
        assert measured["compression_threshold_tokens"] == max(
            0, adjusted - measured["expected_growth_tokens"]
        )
        clear(client, path, current)
        after = resource(client, path + "/context/window")
        assert after["context_epoch"] == measured["context_epoch"] + 1
        assert after["conversation_tokens"] == 0
        assert messages(client, first) == before
        assert client.get(API + "/sessions/missing/context/window").status_code == 404
        assert len(calls) == count


def configure(client, **options):
    settings = client.get(API + "/service/settings").raise_for_status()
    updated = client.patch(
        API + "/service/settings",
        json={"context": options},
        headers={"If-Match": settings.headers["ETag"], "Idempotency-Key": "context-settings"},
    )
    assert updated.is_success, updated.text


def test_expired_preview_must_be_recreated(tmp_path):
    with (
        local_model(route(exchange)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        path, _, observed = prepare(client, endpoint)
        configure(client, preview_ttl_seconds=1)
        preview = compress(client, path, observed)["preview"]
        time.sleep(1.05)
        error = compress(client, path, observed, preview, status=410)
        assert error["error"]["code"] == "preview_expired"


def test_disconnected_preview_is_not_sent_again_after_restart(tmp_path):
    def broken(payload):
        return None if summary_call(payload) else exchange(payload)

    profile = tmp_path / "native"
    with local_model(route(broken)) as (endpoint, calls):
        with native_client(profile) as client:
            path, _, observed = prepare(client, endpoint)
            first = compress(client, path, observed, key="unknown", status=503)
            assert first["error"]["code"] == "operation_result_unknown"
        with native_client(profile) as client:
            again = compress(client, path, observed, key="unknown", status=503)
            assert again["error"]["code"] == "operation_result_unknown"
            assert sum(summary_call(req) for _, _, req in calls) == 1
            assert resource(client, path + "/context") == observed


def test_concurrent_clear_discards_even_a_complete_summary_response(tmp_path):
    entered = threading.Event()
    release = threading.Event()

    def slow(payload):
        if summary_call(payload):
            entered.set()
            assert release.wait(7)
        return exchange(payload)

    with (
        local_model(route(slow)) as (endpoint, calls),
        native_client(tmp_path / "native") as client,
    ):
        path, _, observed = prepare(client, endpoint)
        with ThreadPoolExecutor(max_workers=1) as executor:
            request = executor.submit(compress, client, path, observed, key="slow", status=412)
            try:
                assert entered.wait(6)
                clear(client, path, observed)
            finally:
                release.set()
            error = request.result()
        assert error["error"]["code"] == "version_conflict"
        assert SUMMARY["narrative"] not in str(error)
        assert sum(summary_call(req) for _, _, req in calls) == 1


def test_inline_json_with_duplicate_keys_is_rejected_before_publication(tmp_path):
    def invalid(payload):
        if not summary_call(payload):
            return response("Confirmed.")
        return response('{"narrative":"hidden",' + json.dumps(SUMMARY)[1:])

    with (
        local_model(route(invalid)) as (endpoint, calls),
        native_client(tmp_path / "native") as client,
    ):
        path, _, observed = prepare(client, endpoint)
        error = compress(client, path, observed, key="invalid", status=503)
        assert "hidden" not in str(error)
        assert (
            compress(client, path, observed, key="invalid", status=409)["error"]["code"]
            == "idempotency_conflict"
        )
        assert sum(summary_call(req) for _, _, req in calls) == 1
        assert resource(client, path + "/context") == observed


def test_live_apply_keeps_the_unanswered_question_and_never_executes_the_summary_tool(tmp_path):
    turns = []

    def respond(body):
        if summary_call(body):
            assert len(body["tools"]) == 1
            assert body["tools"][0]["function"]["name"] == "ConversationSummary"
            assert "Original station" in str(body["messages"])
            assert "Which region" not in str(body["messages"])
            return response(tool="ConversationSummary", **SUMMARY)
        turns.append(body["messages"])
        return (
            response(tool="ask_user", prompt="Which region?")
            if len(turns) == 2
            else response("Noted.")
        )

    with local_model(route(respond)) as (endpoint, _), native_client(tmp_path / "native") as client:
        provider(client, endpoint, tools=True)
        first = begin(client, "Original station", harness_mode="standard")
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
        path = "/sessions/" + first["session"]["id"]
        turn = post(
            client,
            path + "/turns",
            {
                "input": {"content_blocks": [{"type": "text", "text": "Ask for my region."}]},
                "development_action": "new",
            },
            status=202,
        )
        target = "/runs/" + turn["run_id"]
        run = resource(client, target, FINAL)
        assert run["status"] == "waiting_input", run
        (question,) = resource(client, target + "/questions")["items"]
        observed = resource(client, path + "/context")
        preview = compress(client, path, observed)["preview"]
        assert preview["usage"]["total_tokens"] == 25
        assert compress(client, path, observed, preview)["effective_at"] == "next_model_call"
        post(
            client,
            target + "/inputs",
            {
                "kind": "answer",
                "question_id": question["id"],
                "expected_generation": run["generation"],
                "input": {"content_blocks": [{"type": "text", "text": "West"}]},
            },
            status=202,
            headers={"If-Match": f'"{run["version"]}"'},
        )
        done = resource(client, target, ("succeeded", "failed", "recovery_required", "paused"))
        assert done["status"] == "succeeded", done
        assert len(turns) == 3
        assert [m["role"] for m in turns[-1]][-3:] == ["assistant", "tool", "user"]
        assert SUMMARY["narrative"] in str(turns[-1])
        assert "West" in str(turns[-1][-1])
        assert "ConversationSummary" not in str(messages(client, first))


def test_a_permission_downgrade_invalidates_a_previously_frozen_preview(tmp_path):
    with (
        local_model(route(exchange)) as (endpoint, calls),
        native_client(tmp_path / "native") as client,
    ):
        provider(client, endpoint)
        project = tmp_path / "synthetic-project"
        project.mkdir()
        first = begin(client, "Read old notes.", project, permission_level="workspace_full")
        path = "/sessions/" + first["session"]["id"]
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
        follow(client, path, "What remains open?")
        observed = resource(client, path + "/context")
        preview = compress(client, path, observed)["preview"]
        session = resource(client, path)
        assert session["permission_level"] == "workspace_full"
        client.patch(
            API + path,
            json={"permission_level": "workspace_readonly"},
            headers={"If-Match": f'"{session["version"]}"'},
        ).raise_for_status()
        error = compress(client, path, observed, preview, status=412)
        assert error["error"]["code"] == "version_conflict"
        assert sum(summary_call(req) for _, _, req in calls) == 1
        assert not any(
            d["code"] == "context_summary_reused"
            for d in resource(client, path + "/context/window")["diagnostics"]
        )


def test_small_context_capacity_summarizes_all_segments_once_and_combines_their_usage(tmp_path):
    original = "A historical paragraph. " * 120
    parts = []

    def controlled(payload):
        if summary_call(payload):
            assert payload["response_format"]["type"] == "json_schema"
            parts.append(payload["messages"][-1]["content"])
            return response(json.dumps({**SUMMARY, "narrative": f"Section {len(parts)}"}))
        return response(original)

    with (
        local_model(route(controlled)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        model = provider(client, endpoint)
        first = begin(client, "Earlier request")
        path = "/sessions/" + first["session"]["id"]
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
        follow(client, path, "New request")
        definition = model["definition"]
        definition["model_profiles"][0].update(context_window_tokens=128960, structured_output=True)
        client.patch(
            API + "/providers/" + model["id"],
            headers={"If-Match": f'"{model["version"]}"'},
            json={"definition": definition},
        ).raise_for_status()
        context = resource(client, path + "/context")
        preview = compress(client, path, context)["preview"]
        assert len(parts) >= 2
        captured = json.loads("".join(parts))
        assert captured[-1]["content"][0]["text"].strip() == original.strip()
        assert preview["usage"]["total_tokens"] == len(parts) * 25
        assert all(f"Section {i + 1}" in preview["summary"] for i in range(len(parts)))
        assert preview["summary"].count("read notes") == 1
