"""Exercise generation-local selections and actual execution through the native API."""

import json
import os

import pytest

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import reviewer
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, messages, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1" or os.name != "nt",
    reason="Requires Windows process isolation and the native service.",
)

ENTRY = "checks/test_rates.py"
SUITE = """import unittest

class Rate(unittest.TestCase):
    def test_identity(self):
        self.assertEqual(2 * 4, 8)

    def test_benchmark(self):
        self.assertEqual(sum(range(10000)), 49995000)
"""


def exercise(tmp_path, develop, *, source=None):
    project = tmp_path / "project"
    project.mkdir()
    if source:
        for path, body in source.items():
            file = project / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(body, encoding="utf-8")
    results = []

    def model(data):
        if choice := _scope_request(data):
            return choice
        if reviewer(data):
            return response(tool="report_missing_evidence", reason="No independent coverage.")
        results[:] = _tool_messages(data)
        return develop(results) or response("The sample is ready.")

    with local_model(route(model)) as (endpoint, _), native_client(tmp_path / "profile") as client:
        provider(client, endpoint, tools=True)
        item = begin(
            client,
            "Develop a sample and check its rates.",
            project,
            permission_level="workspace_full",
            harness_mode="sim",
        )
        run = resource(client, run_path(item), FINAL, seconds=24)
        return results, messages(client, item), run


def test_the_revision_in_a_successful_result_is_usable_for_the_next_edit(tmp_path):
    def create(results):
        if not results:
            return response(tool="write", path="rate.py", content="rate = 4\n")
        if len(results) == 1:
            return response(
                tool="edit",
                name="new",
                path="rate.py",
                expected_digest=results[0].get("revision_ref", "missing"),
                edits=[{"old_text": "4", "new_text": "8"}],
            )
        return None

    results, _, _ = exercise(tmp_path, create)
    assert results[-1].get("status") == "updated", results
    assert (tmp_path / "project" / "rate.py").read_bytes() == b"rate = 8\n"


def test_counterexamples_are_visible_to_the_developer_but_not_persisted_as_effects(tmp_path):
    def create(results):
        if not results:
            return response(
                tool="write", path="rate.py", content="def valid(x):\n    return 2 <= x < 7\n"
            )
        return None

    results, transcript, run = exercise(tmp_path, create)
    assert results[0]["input_probes"][0]["inputs"] == [1, 2, 6, 7]
    assert all("input_probes" not in str(m) for m in transcript)
    assert run["status"] == "succeeded" and not any(
        "reports" in p["details"] for p in run["phases"]
    )


def test_named_selection_runs_only_the_requested_cases_and_reuses_a_valid_benchmark(tmp_path):
    def create(results):
        if not results:
            return response(tool="write", path=ENTRY, content=SUITE)
        if len(results) <= 3 and "test_sets" in results[0]:
            group = "quick" if len(results) == 1 else "benchmark"
            return response(
                tool="run", name=f"phase-{len(results)}", test_set=results[0]["test_sets"][group]
            )
        return None

    results, _, run = exercise(tmp_path, create)
    assert len(results) == 4, results
    created, quick, measured, reused = results
    assert created["test_sets"]["deferred_in_quick"] == ["test_rates.Rate.test_benchmark"]
    assert "test_identity" in quick["stderr"] and "test_benchmark" not in quick["stderr"]
    assert "test_benchmark" in measured["stderr"] and "test_identity" not in measured["stderr"]
    assert reused["reused_measurement"] and reused["process_id"] == measured["process_id"]
    assert reused["new_process_started"] is False
    assert run["status"] == "succeeded" and not any(
        "reports" in p["details"] for p in run["phases"]
    )


def test_implicit_module_selection_refuses_a_same_name_package_in_the_capture(tmp_path):
    def select(results):
        if not results:
            return response(tool="read", name="view", path=ENTRY)
        if len(results) == 1 and "test_sets" in results[0]:
            return response(tool="run", name="select", test_set=results[0]["test_sets"]["quick"])
        return None

    source = {ENTRY: SUITE, "checks/test_rates/__init__.py": SUITE}
    results, _, _ = exercise(tmp_path, select, source=source)
    assert "test_sets" in results[0]
    assert "error" in results[1] and "process_id" not in results[1], results[1]


def test_real_test_output_can_lead_to_a_focused_failure_and_repair_without_a_review(tmp_path):
    reader = """import json, sys
def lookup(text):
    row = json.loads(text)['item']
    return row.get('id')
if __name__ == '__main__':
    print(lookup(sys.argv[1]))
"""
    test = """import unittest, reader
class Entries(unittest.TestCase):
    def test_id(self):
        self.assertEqual(reader.lookup('{"item": {"id": 4}}'), 4)
"""

    def develop(results):
        if not results:
            return response(tool="write", path="checks/reader.py", content=reader)
        if len(results) == 1:
            return response(tool="write", name="tests", path="checks/test_entries.py", content=test)
        if len(results) == 2:
            return response(
                tool="run",
                name="suite",
                program="python",
                cwd="checks",
                argv=["-m", "unittest", "-v"],
            )
        if len(results) in (3, 5):
            ideas = results[2].get("execution_feedback", {}).get("optional_cases", [])
            if not ideas or ideas[0]["kind"] != "mapping_shape":
                return None
            return response(
                tool="run",
                name=f"probe-{len(results)}",
                program="python",
                argv=["-B", "reader.py", json.dumps({"item": ideas[0]["inputs"][0]})],
                cwd="checks",
                input_paths=["checks"],
            )
        if (
            len(results) == 4
            and results[3].get("execution_feedback", {}).get("exception") == "AttributeError"
        ):
            return response(
                tool="edit",
                name="guard",
                path="checks/reader.py",
                expected_digest=results[0]["revision_ref"],
                edits=[
                    {
                        "old_text": "return row.get('id')",
                        "new_text": "return row.get('id') if isinstance(row, dict) else None",
                    }
                ],
            )
        return None

    results, transcript, run = exercise(tmp_path, develop)
    assert results[2]["exit_code"] == 0
    assert results[2]["execution_feedback"]["tests_run"] == 1
    assert len(results) == 6
    assert results[3]["exit_code"] != 0 and results[3]["execution_feedback"]["line"] == 4
    assert results[4]["status"] == "updated"
    assert results[5]["exit_code"] == 0 and results[5]["stdout"].strip() == "None"
    assert not any("execution_feedback" in str(m) for m in transcript)
    assert run["status"] == "succeeded" and not any(
        "reports" in p["details"] for p in run["phases"]
    )
