"""A late model reply must yield to user steering before starting another action."""

import json
import os
from contextlib import contextmanager
from threading import Event
from types import SimpleNamespace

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
from tests.compatibility.test_native_acceptance import reviewer
from tests.compatibility.test_native_background_commands import command
from tests.compatibility.test_native_external_files import decide, pending
from tests.compatibility.test_native_files import _scope_request
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path
from tests.compatibility.test_native_shell_scope import marker_args, shell

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires a native Windows service and an offline loopback provider.",
)

GUIDANCE = "Skip the previous action and answer with text only."


def steer(case):
    run = resource(case.client, case.path)
    return post(
        case.client,
        case.path + "/inputs",
        {
            "kind": "steer",
            "expected_generation": run["generation"],
            "input": {"content_blocks": [{"type": "text", "text": GUIDANCE}]},
        },
        status=202,
        headers={"If-Match": f'"{run["version"]}"'},
    )


@contextmanager
def late_reply(root, tool, args, *, count=1):
    project = root / "project"
    project.mkdir()
    ready = Event()
    release = Event()
    replies = []
    loaded = []

    def reply(body):
        if scope := _scope_request(body):
            return scope
        if reviewer(body):
            return response(tool="report_missing_evidence", reason="No verification required.")
        if ready.is_set():
            replies.append(body["messages"])
            return response("Recorded.")
        offered = {item["function"]["name"] for item in body.get("tools", [])}
        if tool not in offered and not loaded:
            loaded.append(tool)
            return response(tool="search_tools", query=tool, load=True, name="load")
        if tool not in offered:
            return response("Unavailable.")
        ready.set()
        release.wait(8)
        result = response(tool=tool, name="proposal-0", **args)
        for index in range(1, count):
            extra = response(tool=tool, name=f"proposal-{index}", **args)
            result["choices"][0]["message"]["tool_calls"].extend(
                extra["choices"][0]["message"]["tool_calls"]
            )
        return result

    with local_model(route(reply)) as (endpoint, _), native_client(root / "profile") as client:
        provider(client, endpoint, tools=True)
        first = begin(
            client, "Hello.", project, harness_mode="standard", permission_level="workspace_full"
        )
        case = SimpleNamespace(client=client, path=run_path(first), replies=replies)
        try:
            assert ready.wait(6), resource(client, case.path).get("status")
            assert steer(case)["status"] == "pending"
        finally:
            release.set()
        case.run = resource(client, case.path, FINAL)
        yield case


def test_steering_supersedes_a_command_before_process_registration(tmp_path):
    with late_reply(tmp_path, "run_shell", {"program": "node", "argv": ["-p", "42"]}) as case:
        assert not resource(case.client, case.path + "/processes")["items"]
        assert not case.run["pending_input_ids"]
        assert GUIDANCE in str(case.replies[0])


def test_a_superseded_host_call_does_not_issue_an_approval(tmp_path):
    marker = tmp_path / "stale"
    with late_reply(tmp_path, "run_shell", marker_args(marker)) as case:
        assert not case.run["pending_approval_ids"] and not marker.exists()
        assert GUIDANCE in str(case.replies[0])


def test_steering_preserves_tool_pairing_for_the_entire_superseded_batch(tmp_path):
    args = {"path": "stale.txt", "content": "old"}
    with late_reply(tmp_path, "write_file", args, count=3) as case:
        assert not (tmp_path / "project" / "stale.txt").exists()
        assert GUIDANCE in str(case.replies[0])
        assert [
            item["tool_call_id"]
            for item in case.replies[0]
            if item["role"] == "tool" and item["tool_call_id"].startswith("proposal-")
        ] == ["proposal-0", "proposal-1", "proposal-2"]


def test_steering_while_a_question_is_being_proposed_does_not_require_an_answer(tmp_path):
    with late_reply(tmp_path, "ask_user", {"prompt": "Choose a directory."}) as case:
        assert case.run["status"] == "succeeded", case.run.get("reason")
        assert GUIDANCE in str(case.replies[0])


def test_steering_before_an_approval_prevents_the_old_command_from_starting(tmp_path):
    marker = tmp_path / "stale"
    with shell(tmp_path, marker_args(marker)) as case:
        original = pending(case)
        steer(case)
        decide(case, original)
        done = resource(case.client, case.path, [s for s in FINAL if s != "waiting_approval"])
        assert not marker.exists()
        assert not done["pending_input_ids"]
        assert GUIDANCE in str(case.requests[-1]["messages"])


def test_steering_after_process_registration_preserves_the_completed_receipt(tmp_path):
    with command(tmp_path, "in-flight", milliseconds=1500) as case:
        try:
            assert case.started.wait(6)
            steer(case)
        finally:
            case.release.set()
        done = resource(case.client, case.path, FINAL)
        assert not done["pending_input_ids"]
        process = resource(case.client, "/processes/" + case.process)
        assert process["status"] == "exited" and process["exit_code"] == 0
        assert process["stdout_artifact_id"]
        command_record = resource(case.client, "/operations/" + process["operation_id"])
        assert command_record["status"] == "succeeded"


def test_guidance_during_an_inline_workflow_still_delivers_the_addressed_answer(tmp_path):
    topic = {"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]}
    output = {"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}}}
    document = {
        "schema_version": "zeek.workflow/1",
        "id": "approval",
        "version": "1",
        "state_schema": {"type": "object", "properties": {"note": {"type": "string"}}},
        "initial_state": {"note": "Before"},
        "input_schema": topic,
        "output_schema": output,
        "entry": "approve",
        "nodes": {
            "approve": {
                "type": "approval",
                "prompt": "Allow the output?",
                "decision_field": "approved",
                "input_schema": topic,
                "bindings": {"topic": {"from": "/input/topic"}},
                "output_schema": {
                    "type": "object",
                    "required": ["approved", "text"],
                    "properties": {"approved": {"type": "boolean"}, "text": {"type": "string"}},
                },
            }
        },
        "edges": [{"from": "approve", "to": "END"}],
        "output_bindings": {"text": {"from": "/nodes/approve/output/text"}},
    }
    requests = []

    def reply(body):
        if scope := _scope_request(body):
            return scope
        requests.append(body)
        if any(item.get("tool_call_id") == "workflow" for item in body["messages"]):
            return response("Recorded.")
        if "run_workflow" not in {item["function"]["name"] for item in body["tools"]}:
            return response(tool="search_tools", query="run_workflow", load=True, name="load")
        return response(
            tool="run_workflow",
            workflow_id=workflow["id"],
            name="workflow",
            input={"topic": "test"},
        )

    with local_model(route(reply)) as (endpoint, _), native_client(tmp_path / "profile") as client:
        provider(client, endpoint, tools=True)
        workflow = post(
            client,
            "/workflows",
            {
                "name": "Approval",
                "enabled": True,
                "write_scope": {"scope": "user"},
                "document": document,
            },
        )
        first = begin(
            client, "Run the workflow.", harness_mode="standard", permission_level="workspace_full"
        )
        path = run_path(first)
        assert resource(client, path, FINAL)["status"] == "waiting_input"
        (question,) = resource(client, path + "/questions")["items"]
        steer(SimpleNamespace(client=client, path=path))
        current = resource(client, path)
        decision = json.dumps({"approved": True, "text": "Approved output"})
        post(
            client,
            path + "/inputs",
            {
                "kind": "answer",
                "expected_generation": current["generation"],
                "question_id": question["id"],
                "input": {"content_blocks": [{"type": "text", "text": decision}]},
            },
            status=202,
            headers={"If-Match": f'"{current["version"]}"'},
        )
        done = resource(client, path, [s for s in FINAL if s != "waiting_input"])
        assert done["status"] == "succeeded", done.get("reason")
        invocations = resource(client, path + "/invocations")["items"]
        (child,) = [item for item in invocations if item["kind"] == "workflow"]
        assert child["status"] == "succeeded" and len(child["artifact_ids"]) == 1
        output = client.get(f"{API}/artifacts/{child['artifact_ids'][0]}/content")
        assert output.raise_for_status().json() == {"text": "Approved output"}
        assert GUIDANCE in str(requests[-1]["messages"])
