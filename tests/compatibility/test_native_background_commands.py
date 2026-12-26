"""Long-running shell commands must stay owned by the invoking turn."""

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
    provider,
    resource,
)
from tests.compatibility.test_native_acceptance import reviewer
from tests.compatibility.test_native_coordination import wait_for
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the native Windows service and its installed process broker.",
)


@contextmanager
def command(root, action, *, milliseconds=1200):
    project = root / "project"
    project.mkdir()
    row = SimpleNamespace(started=Event(), release=Event(), steps=[], data=[], process=None)
    start = {
        "program": "node",
        "argv": ["-e", f"setTimeout(() => console.log('completed-marker'), {milliseconds})"],
        "background": True,
    }

    def reply(body):
        if scope := _scope_request(body):
            return scope
        if reviewer(body):
            return response(
                tool="report_missing_evidence", reason="No independent project evidence."
            )
        offered = {t["function"]["name"] for t in body.get("tools", [])}
        results = _tool_messages(body)
        key = f"tool-{len(row.steps)}"
        if results:
            row.data.append(results[-1])
        if not row.steps or "run_shell" not in row.steps:
            tool, args = "run_shell", start
        else:
            if not row.process and results:
                row.process = results[-1].get("process_id")
                if row.process:
                    row.started.set()
            if row.process and action == "failed-response":
                return response("Incomplete.", finish="length")
            if row.process and action == "in-flight":
                row.release.wait(6)
                return response("Late.")
            if not row.process or action in row.steps or action is None:
                return response("Recorded.")
            tool, args = action, {"process_id": row.process}
            if tool == "get_process":
                args["wait_seconds"] = 6
            if tool == "write_file":
                args = {"path": "competing.txt", "content": "must not be published"}
        if tool not in offered and "search_tools" in offered and f"load:{tool}" not in row.steps:
            row.steps.append(f"load:{tool}")
            return response(tool="search_tools", query=tool, load=True, name=key)
        row.steps.append(tool)
        return response(tool=tool, name=key, **args)

    with local_model(route(reply)) as (endpoint, _), native_client(root / "profile") as client:
        provider(client, endpoint, tools=True)
        first = begin(
            client,
            "Hello.",
            project,
            harness_mode="standard",
            permission_level="workspace_full",
        )
        row.client = client
        row.path = run_path(first)
        yield row


def test_the_turn_gets_a_process_handle_before_exit_and_can_read_its_output(tmp_path):
    with command(tmp_path, "get_process") as run:
        final = resource(run.client, run.path, FINAL)
        started = [r for r in run.data if r.get("process_id") and r.get("background")]
        assert len(started) == 1, (final.get("reason"), run.steps, run.data)
        assert started[0]["status"] in {"running", "starting"} and "exit_code" not in started[0]
        process = resource(run.client, "/processes/" + run.process)
        assert process["status"] == "exited" and process["exit_code"] == 0
        assert run.data[-1]["stdout"].strip() == "completed-marker"


def test_hosted_command_finishes_before_the_owner_attempts_final_review(tmp_path):
    with command(tmp_path, None) as run:
        final = resource(run.client, run.path, FINAL)
        assert run.process and final["status"] == "failed", (run.steps, run.data)
        assert "Verification" in final["reason"]
        process = resource(run.client, "/processes/" + run.process)
        assert process["status"] == "exited" and process["stdout_artifact_id"]


def test_a_running_command_excludes_competing_workspace_mutations(tmp_path):
    with command(tmp_path, "write_file", milliseconds=2700) as run:
        resource(run.client, run.path, FINAL)
        assert run.process and any("still using" in r.get("error", "") for r in run.data)
        assert not (tmp_path / "project" / "competing.txt").exists()


def test_stop_process_terminates_only_the_owned_background_process(tmp_path):
    with command(tmp_path, "stop_process", milliseconds=15000) as run:
        resource(run.client, run.path, FINAL)
        assert run.process, run.data
        process = resource(run.client, "/processes/" + run.process)
        assert process["status"] == "exited" and process["termination_reason"] == "cancelled"


@pytest.mark.parametrize("in_flight", [False, True])
def test_run_cancellation_reclaims_the_background_process(tmp_path, in_flight):
    with command(tmp_path, "in-flight" if in_flight else None, milliseconds=15000) as run:
        assert run.started.wait(timeout=6), (run.steps, run.data)
        if not in_flight:
            wait_for(
                run.client,
                run.path + "/operations",
                lambda page: (
                    not any(
                        op["status"] == "running"
                        and op["normalized_action"]["tool"] == "model_request"
                        for op in page["items"]
                    )
                ),
            )
        for number in range(12):
            state = resource(run.client, run.path)
            request = run.client.post(
                API + run.path + "/cancel",
                headers={
                    "If-Match": f'"{state["version"]}"',
                    "Idempotency-Key": f"cancel-owned-{number}",
                },
                json={
                    "expected_version": state["version"],
                    "expected_generation": state["generation"],
                    "reason": "Cancel the local sample.",
                },
            )
            if request.status_code != 412:
                break
        assert request.status_code == 202, request.text
        if not in_flight:
            run.release.set()
        final = resource(run.client, run.path, FINAL)
        run.release.set()
        if in_flight:
            assert final["status"] == "recovery_required", final.get("reason")
            outstanding = [
                op
                for op in resource(run.client, run.path + "/operations")["items"]
                if op["status"] in {"unknown", "running"}
            ]
            assert [op["normalized_action"]["tool"] for op in outstanding] == ["model_request"]
            assert outstanding[0]["status"] == "unknown"
        else:
            assert final["status"] == "cancelled", final.get("reason")
        process = resource(run.client, "/processes/" + run.process)
        assert process["status"] == "exited" and process["termination_reason"] == "cancelled"


def test_failed_followup_keeps_the_received_model_receipt_and_closes_the_command(tmp_path):
    with command(tmp_path, "failed-response", milliseconds=15000) as run:
        final = resource(run.client, run.path, FINAL)
        assert final["status"] == "failed", final.get("reason")
        assert "incomplete" in final["reason"].lower()
        process = resource(run.client, "/processes/" + run.process)
        assert process["status"] == "exited" and process["termination_reason"] == "cancelled"
        ops = resource(run.client, run.path + "/operations")["items"]
        assert all(op["status"] not in {"running", "unknown"} for op in ops)
