"""Review the actual changed snapshot after both independent repairs."""

import hashlib
import os
import re

import pytest

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import assignment, report, reviewer
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the native Windows service.",
)

FILE = "security.py"
TEST = "test_threshold.py"
CHECK = """import unittest
from security import minimum_length

class Rule(unittest.TestCase):
    def test_minimum(self):
        self.assertEqual(minimum_length(), 12)
"""


def source(number):
    return f"def minimum_length():\n    return {number}\n"


def defect(criterion, observed, path):
    description = f"The minimum length is {observed} instead of 12."
    return response(
        tool="submit_verification",
        name=f"defect-{observed}",
        status="failed",
        summary=description,
        findings=[description],
        dependency_paths=[path],
        affected_paths=[path],
        process_ids=[],
        acceptance_items=[
            {
                "criterion_id": criterion["criterion_id"],
                "source_passage_ids": [criterion["label"]],
                "requirement": criterion["requirement"],
                "status": "failed",
                "failure_origin": "product",
                "evidence_kind": "inspection",
                "evidence": description,
                "dependency_paths": [path],
            }
        ],
    )


def verified(criterion, process):
    finding = "The public function returns 12."
    return response(
        tool="submit_verification",
        name="validated",
        status="passed",
        summary=finding,
        findings=[],
        dependency_paths=[FILE, TEST],
        affected_paths=[FILE],
        process_ids=[process],
        acceptance_items=[
            {
                "criterion_id": criterion["criterion_id"],
                "source_passage_ids": [criterion["label"]],
                "requirement": criterion["requirement"],
                "status": "passed",
                "evidence_kind": "execution",
                "evidence": finding,
                "dependency_paths": [FILE, TEST],
                "process_ids": [process],
                "scenario": {
                    "given": "The current security module",
                    "when": "Call minimum_length",
                    "then": "12",
                    "observed": "12",
                    "oracle": "The user requires 12.",
                    "assertions": [
                        {
                            "process_id": process,
                            "test_path": TEST,
                            "test_name": "test_threshold.Rule.test_minimum",
                        }
                    ],
                },
            }
        ],
    )


def repair_twice(tmp_path, strategy, *, validate=False, leaf=FILE, submission=None):
    project = tmp_path / "project"
    request = f"Implement a {leaf} function named minimum_length returning 12."
    project.mkdir()
    if validate:
        (project / TEST).write_bytes(CHECK.encode())
    if leaf != FILE:
        (project / leaf).write_bytes(source(9).encode())
    reviews = []
    writes = []
    checks = []
    offered = []
    submitted = []

    def exchange(data):
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            if data["messages"][-1]["role"] != "tool":
                offered.append({entry["function"]["name"] for entry in data["tools"]})
                return response(tool="read_file", name=f"inspect-{len(reviews)}", path=leaf)
            received = _tool_messages(data)
            assigned = assignment(data)["assigned"][0]
            if len(received) == 2:
                checks.append(received[-1])
                if received[-1].get("exit_code") == 0:
                    return verified(assigned, received[-1]["process_id"])
                return response(tool="report_missing_evidence", reason="The check could not run.")
            reviews.append(received[0]["text"])
            if len(reviews) <= 2:
                return defect(assigned, 9 + len(reviews), leaf)
            if validate:
                return response(
                    tool="run_validation",
                    name="verify",
                    program="python",
                    argv=["-B", "-m", "unittest", "-v", "test_threshold"],
                    input_paths=[FILE, TEST],
                )
            return response(tool="report_missing_evidence", reason="No execution was observed.")
        if len(writes) == len(reviews) and len(writes) < 3:
            value = 10 + len(writes)
            writes.append(value)
            if value == 10 and leaf == FILE:
                return response(tool="write_file", name="create", path=leaf, content=source(value))
            previous = source(value - 1)
            return response(
                tool="edit_file",
                name=f"repair-{value}",
                path=leaf,
                expected_digest="sha256:" + hashlib.sha256(previous.encode()).hexdigest(),
                edits=[{"old_text": previous, "new_text": source(value)}],
            )
        if submission and len(writes) == 3 and not submitted:
            if "submit_verification" not in {tool["function"]["name"] for tool in data["tools"]}:
                return response(
                    tool="search_tools", name="load", query="submit_verification", load=True
                )
            assigned = re.search(r"criterion:[a-f0-9]{64}", str(data["messages"]))
            submitted.append(assigned.group())
            return response(
                tool="submit_verification",
                name="partial",
                status=submission,
                summary="The minimum length was updated.",
                findings=[],
                affected_paths=[leaf],
                dependency_paths=[leaf],
                process_ids=[],
                acceptance_items=[
                    {
                        "criterion_id": submitted[0],
                        "source_passage_ids": ["p1"],
                        "requirement": request,
                        "status": submission,
                        "evidence": "The minimum length was updated.",
                        "dependency_paths": [leaf],
                        "process_ids": [],
                    }
                ],
            )
        return response("I updated the minimum length.")

    with local_model(route(exchange)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(
            client,
            request,
            project,
            harness_mode="standard",
            permission_level="workspace_full",
            verification_strategy=strategy,
        )
        path = run_path(session)
        run = resource(client, path, FINAL, seconds=20)
        actors = resource(client, path + "/invocations")["items"]
    assert reviews[:2] == [source(10), source(11)], (
        run["status"],
        run.get("reason"),
        writes,
        reviews,
    )
    assert (project / leaf).read_bytes() == source(12).encode(), (run["status"], run.get("reason"))
    assert all(
        not (tools & {"write_file", "edit_file", "delete_file", "run_shell"}) for tools in offered
    )
    assert run["status"] == ("succeeded" if validate else "failed"), (
        run.get("reason"),
        reviews,
        checks,
    )
    verdict = report(run)
    if submission:
        assert len(submitted) == 1
    assert verdict["status"] == ("passed" if validate else "blocked")
    assert verdict["repair_count"] == 2
    if validate:
        (receipt,) = checks
        assert receipt["exit_code"] == 0
        assert verdict["acceptance_items"][0]["process_ids"] == [receipt["process_id"]]
    return reviews, [
        i["agent_ref"] for i in actors if i["kind"] == "command_check" and i["agent_ref"]
    ]


def test_standard_uses_one_read_only_closure_on_a_new_mandatory_snapshot(tmp_path):
    reviews, actors = repair_twice(tmp_path, "standard")
    assert reviews == [source(10), source(11), source(12)]
    assert sorted(actors) == ["zeekagent:closing-review"] + ["zeekagent:independent-review"] * 2


def test_goal_preserves_the_unverified_snapshot_without_a_third_reviewer(tmp_path):
    reviews, actors = repair_twice(tmp_path, "goal")
    assert reviews == [source(10), source(11)]
    assert actors == ["zeekagent:independent-review"] * 2


@pytest.mark.parametrize("leaf", ["threshold.py", "security.md"])
def test_an_empty_submission_alone_cannot_acquire_a_closing_review(tmp_path, leaf):
    reviews, actors = repair_twice(tmp_path, "standard", leaf=leaf)
    assert reviews == [source(10), source(11)]
    assert actors == ["zeekagent:independent-review"] * 2


@pytest.mark.parametrize("status, closing", [("blocked", True), ("passed", False)])
def test_only_an_explicit_assigned_source_gap_admits_a_citation_review(tmp_path, status, closing):
    reviews, actors = repair_twice(tmp_path, "standard", leaf="threshold.py", submission=status)
    assert reviews == [source(10), source(11)] + ([source(12)] if closing else [])
    assert actors.count("zeekagent:closing-review") == int(closing)


@pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_WINDOWS") != "1", reason="Requires the execution broker."
)
def test_closing_reader_must_prove_the_repair_with_a_current_executed_assertion(tmp_path):
    reviews, actors = repair_twice(tmp_path, "standard", validate=True)
    assert reviews == [source(10), source(11), source(12)]
    assert actors.count("zeekagent:closing-review") == 1
