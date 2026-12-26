"""Later authorized evidence cannot make a submitted decision unpublishable."""

import os
import re

import pytest

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import ASSIGNMENT, assignment, report, reviewer
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the native Windows service.",
)

CONFLICT = """import unittest
from pathlib import Path

class Policy(unittest.TestCase):
    def test_identified_signer(self):
        self.assertIn("Signer", Path("policy.md").read_text())
"""


def submitted(tmp_path, *, strategy="standard", confirm="same", status="passed"):
    project = tmp_path / "project"
    project.mkdir()
    rule = "A signed manifest is mandatory."
    for name in ("policy.md", "other.md"):
        (project / name).write_bytes(f"{rule}\n{rule}\n".encode())
    if confirm == "process":
        (project / "test_policy.py").write_bytes(CONFLICT.encode())
    checks = []
    reviews = []

    def propose(criterion):
        if status != "passed" or (confirm == "reviewer" and not reviews):
            return response(
                tool="submit_verification",
                name="submit",
                status="blocked" if status == "passed" else status,
                summary="The manifest lacks explicit signer details.",
                findings=["No signer is named."] if status == "failed" else [],
                affected_paths=[],
                dependency_paths=["policy.md"],
                process_ids=[],
                acceptance_items=[],
            )
        return response(
            tool="submit_verification",
            name="submit",
            observations=[
                {
                    "criterion_id": criterion,
                    "finding": rule,
                    "citations": [
                        {"path": "policy.md", "quote": "signed manifest", "start_line": 1}
                    ],
                }
            ],
        )

    def exchange(data):
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            if data["messages"][-1]["role"] != "tool":
                reviews.append(assignment(data))
                if strategy == "goal" and len(reviews) == 1:
                    return response(
                        tool="read_file", name="review", path="policy.md", start_line=1, max_lines=1
                    )
            elif strategy == "goal":
                return propose(assignment(data)["assigned"][0]["criterion_id"])
            return response(tool="report_missing_evidence", reason="A new check was unexpected.")
        seen = _tool_messages(data)
        offered = {t["function"]["name"] for t in data["tools"]}
        if "submit_verification" not in offered:
            return response(
                tool="search_tools", name="load", query="submit_verification", load=True
            )
        seen = [item for item in seen if {"text", "action", "exit_code"}.intersection(item)]
        if not seen:
            return response(
                tool="read_file",
                name="original",
                path="other.md" if confirm == "reviewer" else "policy.md",
                start_line=1,
                max_lines=1,
            )
        if len(seen) == 1:
            criterion = re.search(r"criterion:[a-f0-9]{64}", str(data["messages"]))
            return propose(criterion.group(0))
        if len(seen) == 2:
            if confirm == "repeat_submission":
                criterion = re.search(r"criterion:[a-f0-9]{64}", str(data["messages"]))
                reply = propose(criterion.group(0))
                reply["choices"][0]["message"]["tool_calls"][0]["id"] = "recheck"
                return reply
            if confirm == "defect":
                return response(
                    tool="submit_verification",
                    name="recheck",
                    status="failed",
                    summary="The required signer is not identified.",
                    findings=["The signer is absent from policy.md."],
                    affected_paths=[],
                    dependency_paths=["policy.md"],
                    process_ids=[],
                    acceptance_items=[],
                )
            if confirm == "process":
                if "run_validation" not in offered:
                    return response(
                        tool="search_tools", name="check", query="run_validation", load=True
                    )
                return response(
                    tool="run_validation",
                    name="counterexample",
                    program="python",
                    argv=["-B", "-m", "unittest", "-v", "test_policy"],
                    input_paths=["policy.md", "test_policy.py"],
                )
            return response(
                tool="read_file",
                name="confirm",
                path="other.md" if confirm in {"other", "mixed"} else "policy.md",
                start_line=2 if confirm == "range" else 1,
                max_lines=1,
            )
        if len(seen) == 3 and confirm == "mixed":
            return response(
                tool="read_file", name="again", path="policy.md", start_line=1, max_lines=1
            )
        checks.extend(seen)
        return response(rule)

    with local_model(route(exchange)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(
            client, ASSIGNMENT, project, harness_mode="standard", verification_strategy=strategy
        )
        run = resource(client, run_path(session), FINAL, seconds=20)
    assert len(checks) == (4 if confirm == "mixed" else 3), (checks, run.get("reason"))
    assert checks[1]["result"]["status"] == status
    if confirm == "repeat_submission":
        assert checks[2]["result"] == checks[1]["result"], (
            checks[1]["action"],
            checks[2]["action"],
            run["status"],
            run.get("reason"),
        )
        return run, checks[1]["result"], len(reviews)
    if confirm == "defect":
        assert checks[2]["result"]["status"] == "failed"
        return run, checks[1]["result"], len(reviews)
    if confirm == "process":
        assert checks[2]["exit_code"] == 1
        assert "test_identified_signer" in checks[2]["stderr"]
    else:
        assert checks[0]["text"].strip() == checks[2]["text"].strip() == rule
    assert checks[0]["operation_id"] != checks[2]["operation_id"]
    return run, checks[1]["result"], len(reviews)


@pytest.mark.parametrize("strategy", ["standard", "goal"])
def test_a_repeated_read_keeps_the_verified_inspection_and_its_reviewer(tmp_path, strategy):
    run, decision, reviews = submitted(tmp_path, strategy=strategy)
    assert run["status"] == "succeeded", run.get("reason")
    assert report(run) == decision
    assert reviews == int(strategy == "goal")


@pytest.mark.parametrize("status", ["blocked", "failed"])
def test_a_repeated_read_preserves_an_unresolved_verdict(tmp_path, status):
    run, decision, reviews = submitted(tmp_path, status=status)
    assert run["status"] == "failed", run.get("reason")
    assert report(run) == decision
    assert reviews == (2 if status == "blocked" else 0)


@pytest.mark.parametrize("confirm", ["range", "other", "mixed"])
def test_equal_text_from_a_different_page_cannot_reuse_an_old_pass(tmp_path, confirm):
    run, decision, reviews = submitted(tmp_path, confirm=confirm)
    assert run["status"] == "failed", run.get("reason")
    assert report(run)["status"] == "blocked"
    assert report(run)["version"] != decision["version"]
    assert 1 <= reviews <= 2


def test_an_independent_read_cannot_replace_the_developers_own_history(tmp_path):
    run, decision, reviews = submitted(tmp_path, strategy="goal", confirm="reviewer")
    assert run["status"] == "failed", run.get("reason")
    assert report(run)["status"] == "blocked"
    assert report(run)["version"] != decision["version"]
    assert reviews == 2


@pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_WINDOWS") != "1", reason="Requires the execution broker."
)
def test_a_later_failed_check_cannot_be_treated_as_a_duplicate_observation(tmp_path):
    run, decision, _ = submitted(tmp_path, confirm="process")
    assert run["status"] == "failed", run.get("reason")
    assert report(run)["status"] in {"blocked", "failed"}
    assert report(run)["version"] != decision["version"]


@pytest.mark.parametrize(
    "strategy, status, count",
    [
        ("standard", "passed", 0),
        ("goal", "passed", 1),
        ("standard", "blocked", 2),
        ("standard", "failed", 0),
    ],
)
def test_repeating_the_same_verification_retains_the_authorized_conclusion(
    tmp_path, strategy, status, count
):
    run, decision, reviews = submitted(
        tmp_path, strategy=strategy, confirm="repeat_submission", status=status
    )
    assert run["status"] == ("succeeded" if status == "passed" else "failed"), run.get("reason")
    assert report(run) == decision
    assert reviews == count


def test_a_new_failed_submission_cannot_replay_the_previous_goal_pass(tmp_path):
    run, decision, reviews = submitted(tmp_path, strategy="goal", confirm="defect")
    assert run["status"] == "failed", run.get("reason")
    assert report(run)["status"] == "failed"
    assert report(run)["version"] != decision["version"]
    assert reviews == 1
