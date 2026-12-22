"""A fresh passing suite cannot erase a prior test without a matching explanation."""

import hashlib
import os

import pytest

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import assignment, report, reviewer
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1" or os.name != "nt",
    reason="Windows snapshot and execution broker required.",
)
SOURCE = """import unittest

class Rates(unittest.TestCase):
    def test_identity(self):
        self.assertEqual(2 * 4, 8)
"""
NAME = "test_rates.py"
CHANGED = SOURCE.replace("2 * 4", "4 * 2")


def sha(text):
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def revision(tmp_path, *, acknowledge):
    project = tmp_path / "project"
    project.mkdir()
    (project / NAME).write_bytes(SOURCE.encode())
    reviews = []

    def model(data):
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            view = assignment(data)
            reviews.append(view)
            current = view["current_execution"][0]
            pid = current["process_id"]
            assigned = view["assigned"][0]
            item = {
                "requirement": assigned["requirement"],
                "criterion_id": assigned["criterion_id"],
                "source_passage_ids": [assigned["label"]],
                "status": "passed",
                "evidence_kind": "execution",
                "evidence": "Reversing the same factors still verifies eight.",
                "dependency_paths": [NAME],
                "process_ids": [pid],
                "scenario": {
                    "given": "Two factors",
                    "when": "Multiply in reverse order",
                    "then": "Eight",
                    "observed": "Eight",
                    "oracle": "2 times 4",
                    "assertions": [
                        {
                            "process_id": pid,
                            "test_path": NAME,
                            "test_name": "test_rates.Rates.test_identity",
                        }
                    ],
                },
            }
            if acknowledge and view.get("regression_obligations"):
                item["obligation_id"] = view["regression_obligations"][0]["id"]
            return response(
                tool="submit_verification",
                name=f"decision-{len(reviews)}",
                status="passed",
                summary="The revised test passed.",
                findings=[],
                dependency_paths=[NAME],
                affected_paths=[NAME],
                process_ids=[pid],
                acceptance_items=[item],
            )
        observed = _tool_messages(data)
        if not observed:
            return response(
                tool="edit",
                path=NAME,
                expected_digest=sha(SOURCE),
                edits=[{"old_text": "2 * 4", "new_text": "4 * 2"}],
            )
        if len(observed) == 1:
            return response(
                tool="run",
                name="check",
                program="python",
                argv=["-B", "-m", "unittest", "-v", "test_rates"],
                input_paths=[NAME],
            )
        return response("I checked the reverse order.")

    with local_model(route(model)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(
            client,
            "Reverse the factors in the existing check and run it.",
            project,
            permission_level="workspace_full",
        )
        run = resource(client, run_path(session), FINAL, seconds=24)
        assert reviews, (run["status"], run.get("reason"))
        return report(run), reviews[0]


def test_passing_revised_suite_does_not_waive_the_original_test(tmp_path):
    decision, _ = revision(tmp_path, acknowledge=False)
    assert decision["status"] == "blocked"


def test_the_current_replacement_is_bound_to_the_changed_test_versions(tmp_path):
    decision, definition = revision(tmp_path, acknowledge=True)
    [obligation] = definition["regression_obligations"]
    assert obligation["path"] == NAME and obligation["change"] == "modified"
    assert (obligation["before"], obligation["after"]) == (sha(SOURCE), sha(CHANGED))
    assert decision["status"] == "passed", decision["issues"]
