"""Browser evidence projections retain outcomes without repeating unchanged page trees."""

import copy
import json

from zeekagent.modules.execution.internal.runtime.browser_evidence import project_browser_report


def report():
    tree = "".join(f'- button "Berth {index}" [ref=e{index}]\n' for index in range(100))
    return {
        "error": "",
        "assertions": 1,
        "completed_calls": 3,
        "steps": [
            {
                "tool": "browser_click",
                "status": "success",
                "requirement": "Start the shift",
                "text": "Observed page",
                "artifacts": [{"artifact_id": f"tree-{index}"}],
                "snapshots": [{"artifact_id": f"tree-{index}", "text": text, "complete": True}],
            }
            for index, text in enumerate([tree, tree, tree.replace("Berth 50", "Occupied 50")])
        ],
    }


def test_browser_projection_keeps_full_base_and_exact_deltas_without_changing_receipts():
    source = report()
    original = copy.deepcopy(source)
    projected = project_browser_report(source)
    snapshots = [step["snapshots"][0] for step in projected["steps"]]
    assert snapshots[0]["text"] == source["steps"][0]["snapshots"][0]["text"]
    assert snapshots[1]["base_step"] == 0 and snapshots[1]["unified_diff"] == ""
    assert snapshots[2]["base_step"] == 0
    assert '- button "Berth 50"' in snapshots[2]["unified_diff"]
    assert '+- button "Occupied 50"' in snapshots[2]["unified_diff"]
    assert [item["artifact_id"] for item in snapshots] == ["tree-0", "tree-1", "tree-2"]
    assert projected["assertions"] == 1 and projected["completed_calls"] == 3
    assert len(json.dumps(projected)) < len(json.dumps(source)) * 0.6
    assert source == original


def test_review_projection_exposes_all_outcomes_and_preserves_snapshot_artifact_references():
    source = report()
    source["steps"][-1].update(status="error", text="Expected a saved shift; observed empty state")
    source["error"] = "Scenario stopped after the failed assertion"
    projected = project_browser_report(source, review=True)
    assert projected["error"] == source["error"]
    assert [(step["status"], step["text"]) for step in projected["steps"]] == [
        (step["status"], step["text"]) for step in source["steps"]
    ]
    for index, step in enumerate(projected["steps"]):
        assert step["snapshots"] == [
            {"artifact_id": f"tree-{index}", "complete": True, "text_in_artifact": True}
        ]


def test_receipt_review_keeps_one_complete_page_without_hiding_failures_or_older_references():
    source = report()
    source["steps"][-1]["status"] = "error"
    source["error"] = "The last assertion failed"
    source["steps"].append(
        {
            "tool": "browser_snapshot",
            "status": "error",
            "text": "Snapshot was incomplete",
            "snapshots": [{"artifact_id": "partial", "text": "Partial page", "complete": False}],
        }
    )
    original = copy.deepcopy(source)
    projected = project_browser_report(source, review=True, include_latest_snapshot=True)
    assert projected["steps"][2]["snapshots"] == source["steps"][2]["snapshots"]
    for index in (0, 1, 3):
        snapshot = projected["steps"][index]["snapshots"][0]
        assert "text" not in snapshot and snapshot["text_in_artifact"] is True
        assert snapshot["artifact_id"] == source["steps"][index]["snapshots"][0]["artifact_id"]
    assert projected["error"] == source["error"]
    assert [(item["status"], item["text"]) for item in projected["steps"]] == [
        (item["status"], item["text"]) for item in source["steps"]
    ]
    assert projected["assertions"] == source["assertions"]
    assert source == original


def test_receipt_review_does_not_present_an_incomplete_page_as_a_complete_observation():
    source = report()
    for step in source["steps"]:
        step["snapshots"][0]["complete"] = False
    projected = project_browser_report(source, review=True, include_latest_snapshot=True)
    assert all("text" not in step["snapshots"][0] for step in projected["steps"])
    assert all(step["snapshots"][0]["text_in_artifact"] for step in projected["steps"])


def test_incomplete_or_unrecoverable_snapshots_are_never_used_as_delta_bases():
    source = report()
    source["steps"][0]["snapshots"][0]["complete"] = False
    source["steps"][1]["snapshots"][0].pop("artifact_id")
    projected = project_browser_report(source)
    assert all("text" in step["snapshots"][0] for step in projected["steps"])
    assert "text" in project_browser_report(source, review=True)["steps"][1]["snapshots"][0]


def test_old_or_incomplete_browser_reports_keep_their_full_existing_feedback():
    source = {"error": "Transport failed", "steps": [{"text": "Raw error and page feedback"}]}
    assert project_browser_report(source) == source


def test_multiple_trees_in_one_step_keep_an_unambiguous_retained_base():
    source = report()
    other = {"artifact_id": "another", "text": "- another tree\n" * 100, "complete": True}
    source["steps"][0]["snapshots"].append(other)
    source["steps"][1]["snapshots"][0]["text"] = other["text"]
    snapshot = project_browser_report(source)["steps"][1]["snapshots"][0]
    assert snapshot["base_step"] == 0 and snapshot["base_snapshot"] == 1
    assert snapshot["unified_diff"] == ""


def test_browser_delta_preserves_changed_final_lines_without_a_final_newline():
    source = report()
    base = source["steps"][0]["snapshots"][0]["text"].rstrip("\n")
    source["steps"] = source["steps"][:2]
    source["steps"][0]["snapshots"][0]["text"] = base
    source["steps"][1]["snapshots"][0]["text"] = base.replace("Berth 99", "Occupied 99")
    snapshot = project_browser_report(source)["steps"][1]["snapshots"][0]
    assert snapshot["base_step"] == 0
    assert snapshot["unified_diff"].endswith(
        '- button "Berth 98" [ref=e98]\n'
        '-- button "Berth 99" [ref=e99]\n\\ No newline at end of file\n'
        '+- button "Occupied 99" [ref=e99]\n\\ No newline at end of file\n'
    )
