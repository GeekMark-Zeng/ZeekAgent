"""Exercise the shipped process boundary with local, scripted model responses only."""

import json
import os
import threading

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Build the native service first."
)

FINAL = (
    "succeeded",
    "failed",
    "paused",
    "recovery_required",
    "cancelled",
    "waiting_input",
    "waiting_approval",
)
TITLE = "Conversation overview"


def response(text=None, *, finish="stop", tool=None, name="call_1", **arguments):
    message = {"role": "assistant", "content": text}
    if tool:
        finish = "tool_calls"
        message["tool_calls"] = [
            {
                "type": "function",
                "id": name,
                "function": {"name": tool, "arguments": json.dumps(arguments)},
            }
        ]
    return {
        "id": "test_response",
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25},
    }


def route(respond):
    def reply(method, path, data):
        assert method == "POST" and path == "/v1/chat/completions"
        assert data["max_completion_tokens"] == 128_000
        if "conversation title" in str(data["messages"][0]["content"]):
            return response(TITLE)
        return respond(data)

    return reply


def run_path(session):
    return f"/runs/{session['run']['run_id']}"


def messages(client, session):
    result = resource(client, f"/sessions/{session['session']['id']}/messages")
    assert_design_schema("MessagePage", result)
    return result["items"]


def test_conversation_and_title_are_separate_metered_requests(tmp_path):
    with local_model(route(lambda _: response("Hello there"))) as (endpoint, seen):
        with native_client(tmp_path / "native") as client:
            provider(client, endpoint)
            first = begin(client, "Hi", key="first")
            path = run_path(first)
            run = resource(client, path, FINAL)
            assert run["status"] == "succeeded", run.get("reason")
            assert_design_schema("Run", run)
            title = resource(client, f"/jobs/{first['title_job_id']}", FINAL)
            assert title["status"] == "succeeded", title
            assert_design_schema("Job", title)
            assert title["result"]["title"] == TITLE
            assert title["result"]["usage"]["total_tokens"] == run["usage"]["total_tokens"] == 25
            assert run["phases"][-1]["details"]["delivery"]["final_message_id"] in {
                m["id"] for m in messages(client, first) if m["role"] == "assistant"
            }
        with native_client(tmp_path / "native") as client:
            assert begin(client, "Hi", key="first") == first
            assert [m["content_blocks"][0]["text"] for m in messages(client, first)] == [
                "Hi",
                "Hello there",
            ]
        assert len(seen) == 2


def test_incomplete_stream_never_turns_into_a_completed_message(tmp_path):
    def respond(_):
        data = [
            {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "partial"}}]},
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "length"}]},
        ]
        return (
            200,
            (
                "".join("data: " + json.dumps(d) + "\n\n" for d in data) + "data: [DONE]\n\n"
            ).encode(),
            "text/event-stream",
        )

    with local_model(route(respond)) as (endpoint, _), native_client(tmp_path / "native") as client:
        provider(client, endpoint)
        first = begin(client, "Tell me more.")
        run = resource(client, run_path(first), FINAL)
        assert run["status"] == "failed", run
        replies = [m for m in messages(client, first) if m["role"] == "assistant"]
        assert len(replies) == 1 and replies[0]["status"] == "failed"
        assert replies[0]["content_blocks"][0]["text"] == "partial"


def test_answer_after_restart_resumes_same_invocation_without_reissuing_question(tmp_path):
    requests = []

    def respond(body):
        requests.append(body)
        return (
            response(tool="ask_user", prompt="Which region?")
            if len(requests) == 1
            else response("Noted.")
        )

    path = tmp_path / "service"
    with local_model(route(respond)) as (endpoint, _):
        with native_client(path) as client:
            provider(client, endpoint, tools=True)
            first = begin(client, "Ask me for the region.", harness_mode="standard")
            target = run_path(first)
            run = resource(client, target, FINAL)
            assert run["status"] == "waiting_input", run
            (question,) = resource(client, target + "/questions")["items"]
            resource(client, f"/jobs/{first['title_job_id']}", FINAL)
        with native_client(path) as client:
            record = {
                "kind": "answer",
                "question_id": question["id"],
                "expected_generation": run["generation"],
                "input": {"content_blocks": [{"type": "text", "text": "Central"}]},
            }
            post(
                client,
                target + "/inputs",
                record,
                status=202,
                headers={"If-Match": f'"{run["version"]}"'},
            )
            done = resource(client, target, ("succeeded", "failed", "recovery_required", "paused"))
            assert done["status"] == "succeeded", done
            assert len(requests) == 2
            assert [m["role"] for m in requests[-1]["messages"]][-3:] == [
                "assistant",
                "tool",
                "user",
            ]
            assert "Central" in str(requests[-1]["messages"][-1]["content"])
            assert len(resource(client, target + "/invocations")["items"]) == 1


def test_denied_tool_cannot_become_a_write_or_spin(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    count = 0

    def respond(_):
        nonlocal count
        count += 1
        return response(tool="write", path="unsafe.txt", content="forbidden", name=f"tool_{count}")

    with local_model(route(respond)) as (endpoint, _), native_client(tmp_path / "native") as client:
        provider(client, endpoint, tools=True)
        first = begin(client, "Check this workspace.", project)
        run = resource(client, run_path(first), FINAL)
        assert run["status"] == "failed", run
        assert count == 1
        assert not (project / "unsafe.txt").exists()
        assert not any(m["role"] == "tool" for m in messages(client, first))


def test_repeated_unresolved_discovery_yields_without_a_fourth_call(tmp_path):
    count = 0

    def respond(_):
        nonlocal count
        count += 1
        return response(tool="search_tools", query="unknown", load=True, name=f"tool_{count}")

    with local_model(route(respond)) as (endpoint, _), native_client(tmp_path / "native") as client:
        provider(client, endpoint, tools=True)
        first = begin(client, "List an unavailable tool.")
        run = resource(client, run_path(first), FINAL)
        assert run["status"] == "paused", run
        assert count == 3
        assert len([m for m in messages(client, first) if m["role"] == "tool"]) == 3


def test_disconnect_does_not_resubmit_an_uncertain_exchange(tmp_path):
    sent = threading.Event()

    def offline(_):
        sent.set()
        return None

    with local_model(route(offline)) as (endpoint, seen):
        with native_client(tmp_path / "native") as client:
            provider(client, endpoint)
            first = begin(client, "Hello")
            path = run_path(first)
            assert sent.wait(3)
            run = resource(client, path, FINAL)
            assert run["status"] == "recovery_required"
            resource(client, f"/jobs/{first['title_job_id']}", FINAL)
        with native_client(tmp_path / "native") as client:
            assert resource(client, path)["status"] == "recovery_required"
            assert len(seen) == 2
