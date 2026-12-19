"""A receipt index includes observed assertions, never navigation or unexecuted calls."""

from copy import deepcopy

import pytest

from zeekagent.modules.agent.internal.verification.browser_assertion_references import (
    browser_assertion_receipt,
    browser_assertion_references,
)


def scenario():
    return {
        "entry_path": "index.html",
        "input_paths": ["index.html"],
        "engine": "chromium",
        "calls": [
            {"tool": "browser_snapshot", "arguments": {}},
            {
                "tool": "browser_verify_expression",
                "arguments": {"function": "() => document.title", "expected": "Shop"},
                "requirement": "The expected shop is open.",
            },
            {
                "tool": "browser_verify_expression",
                "arguments": {"function": "() => document.body.dataset.saved === 'true'"},
                "requirement": "The next operation is saved.",
            },
        ],
    }


def test_failed_prefix_keeps_its_actual_assertion_without_indexing_future_steps():
    report = {
        "steps": [
            {"tool": "browser_navigate", "status": "success"},
            {"tool": "browser_snapshot", "status": "success"},
            {"tool": "browser_verify_expression", "status": "error"},
        ]
    }
    before = deepcopy(report)
    assert browser_assertion_references("owned-process", scenario(), report) == [
        {
            "reference": {"process_id": "owned-process", "browser_step": 1},
            "requirement": "The expected shop is open.",
            "status": "error",
        }
    ]
    assert report == before


@pytest.mark.parametrize("fault", ["navigation", "mismatch", "status", "extra", "after_error"])
def test_misaligned_or_unconfirmed_browser_results_do_not_supply_citation_indices(fault):
    report = {
        "steps": [
            {"tool": "browser_navigate", "status": "success"},
            {"tool": "browser_snapshot", "status": "success"},
            {"tool": "browser_verify_expression", "status": "success"},
            {"tool": "browser_verify_expression", "status": "success"},
        ]
    }
    if fault == "navigation":
        report["steps"].pop(0)
    elif fault == "mismatch":
        report["steps"][2]["tool"] = "browser_evaluate"
    elif fault == "status":
        report["steps"][2]["status"] = "pending"
    elif fault == "extra":
        report["steps"].append({"tool": "browser_verify_expression", "status": "success"})
    else:
        report["steps"][2]["status"] = "error"
    assert browser_assertion_references("owned-process", scenario(), report) == []


def test_resize_applies_only_to_later_assertions_in_its_own_viewport():
    source = scenario()
    check = source["calls"][1]

    def resize(width):
        return {"tool": "browser_resize", "arguments": {"width": width, "height": 844}}

    source["calls"] = [check, resize(390), check, check, resize(1280), check, resize(390), check]
    report = {
        "steps": [
            {"tool": "browser_navigate", "status": "success"},
            *({"tool": c["tool"], "status": "success"} for c in source["calls"]),
        ]
    }
    receipt = browser_assertion_receipt("owned", source, report, completed=True)
    assert receipt["assertion_viewports"] == {
        "no_browser_resize": [0],
        "390px": [2, 3, 7],
        "1280px": [5],
    }


@pytest.mark.parametrize("fault", ["interrupted", "partial", "last_failed", "mismatch"])
def test_incomplete_processes_do_not_offer_viewport_groups(fault):
    source = scenario()
    report = {
        "steps": [
            {"tool": "browser_navigate", "status": "success"},
            *({"tool": c["tool"], "status": "success"} for c in source["calls"]),
        ]
    }
    if fault == "partial":
        report["steps"].pop()
    elif fault == "last_failed":
        report["steps"][-1]["status"] = "error"
    elif fault == "mismatch":
        report["steps"][1]["tool"] = "browser_resize"
    receipt = browser_assertion_receipt("owned", source, report, completed=fault != "interrupted")
    assert "assertion_viewports" not in receipt
