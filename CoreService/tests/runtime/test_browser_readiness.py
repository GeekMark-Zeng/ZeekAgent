"""Surface missing requested user journeys while the original developer still holds the task."""

import pytest

from zeekagent.modules.agent.internal.runtime.evidence_readiness import readiness_gaps


def evidence(*groups, kind="editing", viewports=("desktop", "narrow"), persistent=True):
    receipts, actions = {}, {}
    for index, group in enumerate(groups):
        pid = f"browser-{index}"
        receipts[pid] = {
            "id": pid,
            "exit_code": 0,
            "status": "exited",
            "termination_reason": "completed",
            "assertion_references": [
                {"reference": {"process_id": pid, "browser_step": i}, "status": "success"}
                for i, (tool, _) in enumerate(group)
                if tool.startswith("verify_")
            ],
        }
        actions[pid] = {
            "validation_backend": "playwright_sdk",
            "browser_scenario": {
                "calls": [{"tool": "browser_" + tool, "arguments": args} for tool, args in group]
            },
        }
    request = "Verify the requested changes in a browser."
    return readiness_gaps(
        request,
        ["index.html"],
        {},
        receipts,
        actions,
        {},
        intent={
            "acceptance_outcomes": [
                {
                    "kind": kind,
                    "viewports": list(viewports),
                    "persistent": persistent,
                    "requirement": request,
                }
            ]
        },
    )


def edit(width):
    return [
        ("resize", {"width": width, "height": 844}),
        ("begin_form_edit", {"target": "form"}),
        ("fill_form", {}),
        ("click", {}),
        ("verify_expression", {}),
        ("reload", {}),
        ("verify_form_values", {}),
    ]


def test_a_narrow_browser_receipt_does_not_cover_the_requested_desktop_edit():
    gaps = evidence(edit(390))
    assert list(gaps) == ["desktop_editing"]
    assert "reload" in gaps["desktop_editing"].lower()


@pytest.mark.parametrize(
    "fault", ["none", "no_baseline", "no_reopen", "unrelated_page", "new_size"]
)
def test_missing_edit_sequence_is_scoped_to_the_relevant_viewport(fault):
    mobile = edit(380)
    if fault == "no_baseline":
        mobile.pop(1)
    elif fault == "no_reopen":
        mobile.pop(-2)
    elif fault == "unrelated_page":
        mobile.insert(-1, ("evaluate", {}))
    elif fault == "new_size":
        mobile.insert(-1, ("resize", {"width": 1280, "height": 800}))
    assert set(evidence(edit(1280), mobile)) == (set() if fault == "none" else {"narrow_editing"})


def test_a_healthy_export_alone_cannot_establish_corrupt_backup_recovery():
    calls = [
        ("download", {"target": "button"}),
        ("verify_expression", {}),
        ("upload", {"download_step": 0}),
        ("verify_expression", {}),
    ]
    assert set(evidence(calls, kind="backup_restore", viewports=())) == {"saved_backup_recovery"}


def test_unrelated_receipts_cannot_supply_the_other_half_of_a_backup_restore():
    before = [
        ("download", {"target": "button"}),
        ("corrupt_saved_json", {"key": "records", "download_step": 0}),
        ("reload", {}),
        ("verify_saved_json", {"key": "records", "state": "protected"}),
    ]
    after = [
        ("upload", {"download_step": 0}),
        ("verify_saved_json", {"key": "records", "state": "restored"}),
        ("reload", {}),
        ("verify_saved_json", {"key": "records", "state": "restored"}),
    ]
    full = evidence(before + after, kind="backup_restore", viewports=())
    assert full == {}
    split = evidence(before, [before[0], *after], kind="backup_restore", viewports=())
    assert set(split) == {"saved_backup_recovery"}
