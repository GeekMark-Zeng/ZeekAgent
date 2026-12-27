"""Review a real deletion and execution without allowing a missing file to prove itself."""

import os

import pytest

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import assignment, report, reviewer
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_regression_gate import sha
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1" or os.name != "nt",
    reason="Windows snapshot and execution broker required.",
)

OLD = "retired.py"
ORIGINAL = "def price(): return 8\n"
INPUTS = ["current.py", "test_rates.py"]


def removal(tmp_path, *, acknowledge):
    project = tmp_path / "project"
    project.mkdir()
    (project / OLD).write_bytes(ORIGINAL.encode())
    (project / INPUTS[0]).write_bytes(b"def price(): return 2 * 4\n")
    (project / INPUTS[1]).write_bytes(
        b"import unittest, current\n"
        b"class Rates(unittest.TestCase):\n"
        b"    def test_price(self):\n"
        b"        self.assertEqual(current.price(), 8)\n"
    )
    reviews = []

    def model(data):
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            view = assignment(data)
            reviews.append(view)
            assigned = view["assigned"][0]
            receipt = view["current_execution"][0]["process_id"]
            item = {
                "status": "passed",
                "requirement": assigned["requirement"],
                "criterion_id": assigned["criterion_id"],
                "source_passage_ids": [assigned["label"]],
                "dependency_paths": INPUTS,
                "process_ids": [receipt],
                "evidence_kind": "execution",
                "evidence": "After retiring the old module, the active price remained eight.",
                "scenario": {
                    "given": "The active pricing module",
                    "when": "Query price",
                    "then": "Eight",
                    "observed": "Eight",
                    "oracle": "Retain the existing price of eight",
                    "assertions": [
                        {
                            "process_id": receipt,
                            "test_name": "test_rates.Rates.test_price",
                            "test_path": INPUTS[1],
                        }
                    ],
                },
            }
            if acknowledge:
                item["removed_paths"] = [OLD]
            return response(
                tool="submit_verification",
                name=f"review-{len(reviews)}",
                status="passed",
                summary="The active rate is unchanged.",
                findings=[],
                dependency_paths=INPUTS,
                affected_paths=[OLD],
                process_ids=[receipt],
                acceptance_items=[item],
            )
        calls = _tool_messages(data)
        if not calls:
            return response(tool="search_tools", name="discover", query="delete_file", load=True)
        if len(calls) == 1:
            return response(tool="delete_file", path=OLD, expected_digest=sha(ORIGINAL))
        if len(calls) == 2:
            return response(
                tool="run_validation",
                name="rates",
                program="python",
                argv=["-B", "-m", "unittest", "-v", "test_rates"],
                input_paths=INPUTS,
            )
        return response("Removed the old module and checked the active rate.")

    with local_model(route(model)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(
            client,
            "Delete retired.py and test that current.py still returns eight.",
            project,
            harness_mode="standard",
            permission_level="workspace_full",
        )
        run = resource(client, run_path(session), FINAL, seconds=24)
        assert not (project / OLD).exists(), (run["status"], run.get("reason"))
        assert reviews, (run["status"], run.get("reason"))
        return report(run), reviews


def test_removal_and_its_independently_checked_replacement_close_the_same_requirement(tmp_path):
    decision, reviews = removal(tmp_path, acknowledge=True)
    assert decision["status"] == "passed", decision
    assert len(reviews) == 1
    assert reviews[0]["removed_files"] == [{"path": OLD, "before": sha(ORIGINAL)}]
    assert decision["acceptance_items"][0]["removed_paths"] == [OLD]


def test_a_green_suite_does_not_implicitly_cover_all_deletions(tmp_path):
    decision, _ = removal(tmp_path, acknowledge=False)
    assert decision["status"] == "blocked"


@pytest.mark.parametrize(
    ("directory", "count", "issue", "limit"),
    [("tests", 65, "regression_limit", 64), ("retired", 257, "removal_limit", 256)],
)
def test_more_changed_files_than_report_slots_do_not_start_a_futile_verifier(
    tmp_path, directory, count, issue, limit
):
    project = tmp_path / "project"
    folder = project / directory
    folder.mkdir(parents=True)
    prefix = "test" if directory == "tests" else "item"
    for number in range(count):
        (folder / f"{prefix}_{number}.py").write_bytes(b"def test_existing(): pass\n")
    reviews = []

    def model(data):
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            reviews.append(assignment(data))
            return response(tool="report_missing_evidence", reason="No replacement tests yet.")
        calls = _tool_messages(data)
        if not calls:
            return response(
                tool="search_tools", name="discover", query="delete_directory", load=True
            )
        if len(calls) == 1:
            return response(tool="delete_directory", path=directory)
        return response(f"Removed the old {directory} directory.")

    with local_model(route(model)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(
            client,
            f"Delete the old {directory} directory.",
            project,
            harness_mode="standard",
            permission_level="workspace_full",
        )
        run = resource(client, run_path(session), FINAL, seconds=24)
        assert not folder.exists(), (run["status"], run.get("reason"))
        assert not reviews
        result = report(run)
        assert result["status"] == "blocked" and issue in result["issues"]
        assert str(limit) in run["reason"]
