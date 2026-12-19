"""Surface missing requested user journeys while the original developer still holds the task."""

from types import SimpleNamespace

import pytest

from zeekagent.adapters.engines.langgraph.verification import evidence_readiness, verification_reuse
from zeekagent.adapters.engines.langgraph.verification.evidence_readiness import (
    check_readiness,
    readiness_gaps,
)
from zeekagent.domain.file_snapshots import FileManifest


def recorded(*groups):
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
    return receipts, actions


def evidence(*groups, kind="editing", viewports=("desktop", "narrow"), persistent=True):
    receipts, actions = recorded(*groups)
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


@pytest.mark.parametrize("kind", ["navigation", "behavior", "data_semantics"])
async def test_explicit_viewport_contract_checks_missing_resize_without_browser_keyword(
    monkeypatch, kind
):
    message = "Complete the offline game and verify the full experience."
    group = [("click", {}), ("press_keys", {}), ("verify_expression", {})]
    receipts, actions = recorded(group, [("resize", {"width": 390}), *group])

    async def assigned(parent):
        return [SimpleNamespace(text=message, local_text=None)]

    async def reusable(parent, snapshot, *, observations):
        observations[0].update(actions)
        return receipts

    monkeypatch.setattr(evidence_readiness, "assigned_sources", assigned)
    monkeypatch.setattr(verification_reuse, "reusable_processes", reusable)
    config = SimpleNamespace(
        workflow_parent=None, harness=SimpleNamespace(enables=lambda key: True)
    )
    parent = SimpleNamespace(
        configuration=config, mutations=SimpleNamespace(writes=SimpleNamespace(store=None))
    )
    outcome = {
        "kind": kind,
        "viewports": ["desktop", "narrow"],
        "persistent": False,
        "requirement": message,
    }
    state = {"messages": [], "intent": {"acceptance_outcomes": [outcome]}}
    feedback = await check_readiness(parent, state, {}, FileManifest(), ["bridge.mjs"], True)
    assert feedback is not None
    assert feedback["verification_status"] == "entry_incomplete"
    text = feedback["messages"][-1].text
    assert "desktop_" + kind in text and "768" in text
    assert "narrow_" not in text


@pytest.mark.parametrize("kind", ["behavior", "transaction", "documentation"])
def test_non_visual_outcomes_do_not_add_browser_work_to_cli(kind):
    request = "Validate the CLI."
    outcome = {"kind": kind, "viewports": [], "persistent": True, "requirement": request}
    assert (
        readiness_gaps(
            request, ["inventory.py"], {}, {}, {}, {}, intent={"acceptance_outcomes": [outcome]}
        )
        == {}
    )


def test_backup_contract_requires_the_restore_journey_even_without_a_browser_keyword():
    request = "Restore saved records."
    outcome = {
        "kind": "backup_restore",
        "viewports": [],
        "persistent": True,
        "requirement": request,
    }
    gaps = readiness_gaps(
        request, ["app.js"], {}, {}, {}, {}, intent={"acceptance_outcomes": [outcome]}
    )
    assert "saved_backup_recovery" in gaps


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
