"""A receipt index includes observed assertions, never navigation or unexecuted calls."""

from copy import deepcopy

import pytest

from zeekagent.modules.agent.internal.runtime.browser_assertion_references import (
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
