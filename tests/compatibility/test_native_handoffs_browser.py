"""User project WSGI over the paired Chromium worker, the Rust host and Windows PSEC."""

import json
import os

import httpx
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_browser_delivery import (
    FIXED,
    JOINT,
    NEIGHBOR,
    PAGE,
    SERVICE,
    scenario,
)
from tests.benchmarks.native_service import launched, paired
from tests.compatibility.native_service import local_model, resource
from tests.compatibility.test_native_acceptance import assignment, reviewer
from tests.compatibility.test_native_coordination import wait_for
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_handoffs import PURPOSE, exchange_fixture, withdraw, workspaces
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.getenv("STUDIO_LIVE_RUNTIME") != "1"
    or os.getenv("ZEEK_NATIVE_HTTP") != "1"
    or os.name != "nt",
    reason="Requires an explicitly selected local native server, isolated worker and Chromium.",
)

UNIT = """import io
import json
import unittest
from ledger import application


class TestService(unittest.TestCase):
    def test_reopen(self):
        def invoke(method, path, data=None):
            env = {"PATH_INFO": path, "REQUEST_METHOD": method,
                   "wsgi.input": io.BytesIO(json.dumps(data).encode())}
            return json.loads(b"".join(application(env, lambda status, headers: None)))

        created = invoke("POST", "/records", {"name": "dock"})
        self.assertEqual(invoke("GET", "/records/" + created["record_id"])["name"], "dock")
"""


def verify(items, process, paths, affected, *, labels=None):
    return response(
        tool="submit_verification",
        name="publish-report",
        status="passed",
        summary="Checked creation and reopening using the declared entry.",
        findings=[],
        dependency_paths=paths,
        affected_paths=[affected],
        process_ids=[process],
        acceptance_items=[
            {
                "requirement": requirement,
                **({"source_passage_ids": [labels[requirement]]} if labels else {}),
                "status": "passed",
                "evidence_kind": "execution",
                "evidence": "Saved a named record and reopened the same identifier.",
                "dependency_paths": paths,
                "process_ids": [process],
                "scenario": {
                    "given": "A new isolated service.",
                    "when": "Create a record and load its assigned id.",
                    "then": "The freshly saved name is returned.",
                    "observed": "The same record name was returned.",
                    "oracle": "The value at the assigned id must match the submitted name.",
                    "assertions": [{"process_id": process, **ref}],
                },
            }
            for requirement, ref in items
        ],
    )


def model(producer, recipient, traces, *, implicit_mount):
    first = f'Run the local service check in "{producer}".'
    second = f'Run the local page check in "{recipient}".'
    proposed = {
        "summary": "Check an adopted service",
        "proposals": [
            {"outcome": "Publish service", "workspace_reference": str(producer)},
            {"outcome": "Exercise the page", "workspace_reference": str(recipient)},
        ],
        "dependencies": [{"upstream_index": 0, "downstream_index": 1, "required_result": PURPOSE}],
        "source_assignments": [
            {"quote": first, "owner_index": 0, "participant_indices": [0]},
            {"quote": second, "owner_index": 1, "participant_indices": [1]},
            {"quote": JOINT, "owner_index": 1, "participant_indices": [0, 1]},
        ],
    }
    api_files = ["ledger.py", "test_ledger.py"]
    web_files = ["index.html", "service.py", "adapter.js"]

    def reply(data):
        if "Propose the outcomes" in str(data["messages"][0]):
            return response(json.dumps(proposed))
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            intent = assignment(data)
            reports = intent["current_execution"]
            traces.append(("review", reports))
            labels = {r["requirement"]: r["label"] for r in intent["assigned"]}
            for observed in reports:
                if set(labels) == {first} and observed["tests"]:
                    return verify(
                        [
                            (
                                first,
                                {
                                    "test_path": "test_ledger.py",
                                    "test_name": "test_ledger.TestService.test_reopen",
                                },
                            )
                        ],
                        observed["process_id"],
                        observed["inputs"],
                        "ledger.py",
                        labels=labels,
                    )
                if set(labels) == {second, JOINT} and {1, 4} <= set(observed["browser_steps"]):
                    return verify(
                        [(second, {"browser_step": 1}), (JOINT, {"browser_step": 4})],
                        observed["process_id"],
                        observed["inputs"],
                        "service.py",
                        labels=labels,
                    )
            return response(tool="report_missing_evidence", reason="Missing verified execution.")
        results = _tool_messages(data)
        step = len(results)
        previous = results[-1] if results else {}
        service = "Publish service" in str(data["messages"])
        traces.append(("server" if service else "page", step, str(previous)[-480:]))
        if service:
            if step == 0:
                return response(
                    tool="write_file", name="publish", path="ledger.py", content=SERVICE
                )
            if step == 1:
                return response(
                    tool="run_validation",
                    name="actual-api",
                    program="python",
                    argv=["-m", "unittest", "-v", "test_ledger"],
                    input_paths=api_files,
                )
            if step == 2 and previous.get("exit_code") == 0:
                return verify(
                    [
                        (
                            first,
                            {
                                "test_path": "test_ledger.py",
                                "test_name": "test_ledger.TestService.test_reopen",
                            },
                        )
                    ],
                    previous["process_id"],
                    api_files,
                    "ledger.py",
                )
            return response("Service check completed.")
        if step == 0:
            return response(tool="list_handoffs", name="grants")
        grant = results[0].get("items", [{}])[0].get("id")
        if step == 1:
            return response(tool="read_handoff", name="adopt", handoff_id=grant)
        if step == 2 and "text" in previous:
            return response(
                tool="write_file", name="import", path="service.py", content=previous["text"]
            )
        if step == 3:
            plan = scenario(grant, web_files)
            if implicit_mount:
                del plan["service"]["mount"]
            plan["calls"][1]["requirement"] = second
            return response(tool="run_browser", name="browser", **plan)
        if step == 4 and previous.get("process_id"):
            return verify(
                [(second, {"browser_step": 1}), (JOINT, {"browser_step": 4})],
                previous["process_id"],
                web_files,
                "service.py",
            )
        return response("The page check finished.")

    return "\n".join([first, second, JOINT]), reply


@pytest.mark.parametrize(
    ("same_name", "implicit_mount"), [(False, False), (True, False), (False, True)]
)
async def test_joint_promotion_requires_an_actual_round_trip_to_the_adopted_record(
    tmp_path, same_name, implicit_mount
):
    traces = []
    profile = tmp_path / "profile"
    with launched(profile) as (child, key, url):
        async with paired(tmp_path / "browser", key, url) as group:
            with httpx.Client(base_url=url, trust_env=False, timeout=8) as client:
                source, sink, rule = workspaces(client, tmp_path)
                rule["path"] = "ledger.py"
                (source / "test_ledger.py").write_text(UNIT, encoding="utf-8")
                (sink / "index.html").write_text(PAGE, encoding="utf-8")
                (sink / "adapter.js").write_text(NEIGHBOR if same_name else FIXED, encoding="utf-8")
                text, exchange = model(source, sink, traces, implicit_mount=implicit_mount)
                with local_model(route(exchange)) as (endpoint, _):
                    path, epoch, first, second = exchange_fixture(
                        tmp_path, client, endpoint, rule, text
                    )
                    producer = wait_for(client, first, lambda v: v.get("run_id"))
                    written = resource(client, "/runs/" + producer["run_id"], FINAL)
                    assert written["status"] == "succeeded", (written.get("reason"), traces)
                    recipient = wait_for(client, second, lambda v: v.get("run_id"))
                    ran = resource(client, "/runs/" + recipient["run_id"], FINAL, seconds=40)
                    attempts = resource(client, second + "/joint-attempts")
                    assert_design_schema("HyperJointAttemptPage", attempts)
                    assert len(attempts["items"]) == 1, (
                        ran.get("status"),
                        ran.get("reason"),
                        traces,
                    )
                    attempt = attempts["items"][0]
                    assert attempt["source"]["producer_task_id"] == producer["id"]
                    check = attempt["check"]
                    assert check["value_confirmed"]
                    assert check["resource_confirmed"] is not same_name
                    assert check["requirement"] == JOINT
                    assert check["status"] == ("failed" if same_name else "passed")
                    assert check["write"]["settled_step"] < check["read"]["started_step"]
                    assert (sink / "service.py").read_bytes() == (source / "ledger.py").read_bytes()
                    goal = resource(client, path)
                    assert goal["closure"] == ("open" if same_name else "completed"), (
                        ran.get("reason"),
                        traces,
                    )
                    if not same_name:
                        assert ran["status"] == "succeeded"
                        assert_design_schema("HyperObjectiveDetail", goal)
                        delivery = goal["completion"]
                        (reference,) = delivery["joint_reports"]
                        assert reference["artifact_id"] == attempt["report_artifact_id"]
                        items = resource(
                            client, path + "/deliveries/" + delivery["id"] + "/outcomes"
                        )
                        assert_design_schema("HyperDeliveryOutcomePage", items)
                        (joint,) = [r for r in items["items"] if r["state"] == "joint_verified"]
                        assert joint["joint_check"] == check
                        designation = resource(client, path + "/inputs")["items"][0][
                            "file_handoffs"
                        ][0]
                        withdraw(client, path, epoch, designation)
                        assert resource(client, path)["closure"] == "open"
                        stale = resource(
                            client, path + "/deliveries/" + delivery["id"] + "/outcomes"
                        )
                        assert [item["state"] for item in stale["items"]].count(
                            "local_verified"
                        ) == 1
                        assert [item["state"] for item in stale["items"]].count(
                            "evidence_stale"
                        ) == 2
                        assert not any(
                            item.get("joint_check") or item.get("file_version")
                            for item in stale["items"]
                        )
                    assert child.poll() is None and group.returncode is None
                    assert not (source / "service.py").exists()
