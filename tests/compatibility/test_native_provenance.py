"""Initial observations come from a stopped snapshot, never from model assertions."""

import os

import pytest

from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import assignment, report, reviewer
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1" or os.name != "nt",
    reason="Run with the Windows service and isolated input capture.",
)

PATH = "delivery/case.py"
BODY = "print(11)\n"


def snapshot(
    tmp_path, *, initial="empty", root_read=False, before_review=None, missing_artifact=False
):
    project = tmp_path / "project"
    project.mkdir()
    (project / "elsewhere").mkdir()
    (project / "elsewhere" / "private.log").write_bytes(b"unrelated\n")
    if initial != "absent":
        (project / "delivery").mkdir()
    if initial == "occupied":
        (project / "delivery" / "prior.txt").write_bytes(b"other\n")
    reviews = []

    def fixture(data):
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            reviews.append(assignment(data))
            return response(tool="report_missing_evidence", reason="No behavioral assertion.")
        seen = _tool_messages(data)
        if len(seen) == 0:
            return response(tool="write_file", path=PATH, content=BODY)
        if len(seen) == 1:
            return response(
                tool="list_directory", name="check", path="." if root_read else "delivery"
            )
        if len(seen) == 2:
            return response(
                tool="edit_file",
                name="change",
                path=PATH,
                expected_digest=seen[0]["digest"],
                edits=[{"old_text": "11", "new_text": "12"}],
            )
        if len(seen) == 3:
            return response(
                tool="run_validation",
                name="verify",
                program="python",
                argv=["-B", PATH],
                input_paths=[PATH],
            )
        if len(seen) == 4 and missing_artifact:
            return response(tool="search_tools", name="discover", query="read_artifact", load=True)
        if len(seen) == 5 and missing_artifact:
            return response(tool="read_artifact", name="miss", artifact_id="artifact_" + "1" * 32)
        if missing_artifact:
            assert "artifact" in seen[-1].get("error", "").lower()
        if before_review is not None:
            before_review(project)
        return response("Finished the example.")

    with (
        local_model(route(fixture)) as (endpoint, _),
        native_client(tmp_path / "profile") as client,
    ):
        provider(client, endpoint, tools=True)
        item = begin(
            client,
            "Build and verify a small example in the delivery directory.",
            project,
            permission_level="workspace_full",
            verification_strategy="goal",
        )
        run = resource(client, run_path(item), FINAL, seconds=24)
        assert reviews, (run["status"], run.get("reason"))
        assert report(run)["status"] == "blocked"
        return reviews[0]


def test_initially_empty_tree_reports_only_its_checked_chain_and_closed_test(tmp_path):
    start = snapshot(tmp_path)["task_start"]
    assert start["empty_captured_subtrees"] == ["delivery"]
    assert "absent_from_capture" not in start and "private.log" not in str(start)
    counts = start["recorded_operations"]
    assert counts["file_edits"] == 2
    assert counts["created_and_traced_files"] == 1
    assert counts["directory_listings"] == 1
    assert counts["snapshot_validations"] == counts["isolated_root_validations"] == 1


def test_absence_from_starting_snapshot_never_establishes_an_empty_directory(tmp_path):
    start = snapshot(tmp_path, initial="absent")["task_start"]
    assert start["absent_from_capture"] == ["delivery"]
    assert "empty_captured_subtrees" not in start
    assert "created_and_traced_files" not in start["recorded_operations"]


def test_occupied_baseline_does_not_claim_a_clean_build(tmp_path):
    assert "task_start" not in snapshot(tmp_path, initial="occupied")


def test_unrecorded_new_file_prevents_a_complete_creation_count(tmp_path):
    payload = snapshot(
        tmp_path,
        before_review=lambda root: (root / "delivery" / "extra").write_bytes(
            b"outside the journal"
        ),
    )
    assert "created_and_traced_files" not in payload["task_start"]["recorded_operations"]


def test_out_of_tree_listing_cannot_be_counted_as_an_in_scope_read(tmp_path):
    start = snapshot(tmp_path, root_read=True)["task_start"]
    assert "directory_listings" not in start.get("recorded_operations", {})


def test_a_failed_artifact_lookup_does_not_erase_or_count_as_a_file_read(tmp_path):
    counts = snapshot(tmp_path, missing_artifact=True)["task_start"]["recorded_operations"]
    assert counts["failed_artifact_reads"] == 1
    assert counts["directory_listings"] == 1 and counts["file_reads"] == 0
