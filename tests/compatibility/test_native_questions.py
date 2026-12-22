"""Durable user questions pass through the production scheduler and HTTP answer endpoint."""

import os
import secrets

import pytest

from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    provider,
    resource,
)
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Build the native service first."
)

OPTIONS = ["East", "West"]


def script(observed):
    def answer(body):
        observed.append(body)
        if "ask_user" not in {tool["function"]["name"] for tool in body["tools"]}:
            return response(tool="search_tools", name="discover", query="ask_user", load=True)
        if any(
            msg["role"] == "tool" and msg.get("tool_call_id") == "region"
            for msg in body["messages"]
        ):
            return response("Noted.")
        return response(tool="ask_user", name="region", prompt="Which region?", options=OPTIONS)

    return route(answer)


def ask(client, endpoint, mode):
    provider(client, endpoint, tools=True)
    first = begin(client, "Ask which region to use.", harness_mode=mode)
    target = run_path(first)
    run = resource(client, target, FINAL)
    assert run["status"] == "waiting_input"
    (question,) = resource(client, target + "/questions")["items"]
    resource(client, "/jobs/" + first["title_job_id"], FINAL)
    return first["session"]["id"], target, run, question


def answer(client, target, run, question, data):
    return client.post(
        API + target + "/inputs",
        headers={
            "Idempotency-Key": secrets.token_hex(16),
            "If-Match": f'"{run["version"]}"',
        },
        json={
            "kind": "answer",
            "input": data,
            "question_id": question["id"],
            "expected_generation": run["generation"],
        },
    )


def text(value):
    return {"type": "text", "text": value}


@pytest.mark.parametrize("mode", ["standard", "sim"])
def test_choices_survive_restart_and_are_examples_not_a_mandatory_enum(tmp_path, mode):
    observed = []
    with local_model(script(observed)) as (endpoint, _):
        with native_client(tmp_path / "profile") as client:
            _, path, run, before = ask(client, endpoint, mode)
        with native_client(tmp_path / "profile") as client:
            (question,) = resource(client, path + "/questions")["items"]
            assert before == question
            schema = question["input_schema"]["properties"]["content_blocks"]
            assert schema["items"]["properties"]["text"]["examples"] == OPTIONS
            count = len(observed)
            submitted = answer(
                client,
                path,
                run,
                question,
                {"content_blocks": [text("Central")], "attachments": [], "mentioned_agents": []},
            )
            assert submitted.status_code == 202
            assert (
                resource(client, path, ("succeeded", "failed", "recovery_required"))["status"]
                == "succeeded"
            )
            assert len(observed) == count + 1
            assert "Central" in str(observed[-1]["messages"][-1]["content"])


@pytest.mark.parametrize("invalid", ["multiple", "too-long", "attachment"])
def test_invalid_answer_cannot_consume_the_pending_question(tmp_path, invalid):
    observed = []
    with (
        local_model(script(observed)) as (endpoint, _),
        native_client(tmp_path / "native") as client,
    ):
        session, path, run, question = ask(client, endpoint, "standard")
        data = {"content_blocks": [text("East")]}
        if invalid == "multiple":
            data["content_blocks"].append(text("West"))
        elif invalid == "too-long":
            data["content_blocks"] = [text("x" * 16385)]
        else:
            uploaded = client.post(
                API + "/artifacts",
                files={"file": ("readme.txt", b"not an answer", "text/plain")},
                data={"purpose": "message", "session_id": session},
                headers={"Idempotency-Key": "question-file"},
            )
            assert uploaded.status_code == 201
            data["attachments"] = [uploaded.json()["id"]]
        count = len(observed)
        rejected = answer(client, path, run, question, data)
        assert rejected.status_code == 422
        assert resource(client, path + "/questions")["items"] == [question]
        assert not resource(client, path + "/inputs")["items"]
        assert len(observed) == count
        accepted = answer(client, path, run, question, {"content_blocks": [text(OPTIONS[0])]})
        assert accepted.status_code == 202
        assert (
            resource(client, path, ("succeeded", "failed", "recovery_required"))["status"]
            == "succeeded"
        )
        assert len(observed) == count + 1
