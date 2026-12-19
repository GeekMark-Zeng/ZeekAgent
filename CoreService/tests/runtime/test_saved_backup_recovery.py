"""A quota retry does not prove a workable recovery path for an unreadable stored ledger."""

import pytest

from zeekagent.domain.verification import VerificationCheck, VerificationReport
from zeekagent.modules.agent.internal.verification.behavior_coverage import (
    coverage_checks,
    enforce_behavior_coverage,
)


def declared(goal: bool):
    intent = {
        "verification_risks": ["data_integrity"],
        "acceptance_outcomes": [
            {
                "requirement": "Keep edited quantities after reload.",
                "kind": "editing",
                "viewports": ["desktop"],
                "persistent": True,
            },
            {
                "requirement": "Restore valid backups and reject invalid input.",
                "kind": "data_semantics",
                "viewports": [],
                "persistent": False,
            },
        ],
    }
    base = VerificationCheck(
        name="acceptance", stage="review", instructions="Use the actual application."
    )
    check = coverage_checks([base.model_dump(mode="json")], intent, ["index.html"], goal=goal)[0]
    return VerificationCheck.model_validate(check)


@pytest.mark.parametrize("goal", [False, True])
def test_persistent_data_import_has_a_separate_unreadable_backup_obligation(goal):
    names = {item.id for item in declared(goal).coverage_requirements}
    assert {"failure_recovery", "saved_backup_recovery"} <= names


def assessed(calls, refs, *, inspection=False):
    check = declared(True)
    recovery = next(
        item for item in check.coverage_requirements if item.id == "saved_backup_recovery"
    )
    check = check.model_copy(
        update={"coverage_requirements": [recovery], "outcome_requirements": []}
    )
    item = {
        "coverage_id": recovery.id,
        "requirement": recovery.requirement,
        "status": "passed",
        "evidence": "The inspected source uses IndexedDB for durable rows, not Web Storage."
        if inspection
        else "The selected saved ledger was observed at each cited step.",
        "dependency_paths": ["index.html"],
        "process_ids": ["browser"],
        "evidence_kind": "inspection" if inspection else "execution",
    }
    if not inspection:
        item["scenario"] = {
            "given": "An exported ledger has two units in its saved record.",
            "when": "Protect the existing data, import the owned backup and reopen.",
            "then": "The same product has two units after reopening.",
            "observed": "The recorded checks support the submitted claims.",
            "oracle": "The fixture's original product and quantity specify the result.",
            "assertions": [{"process_id": "browser", "browser_step": i} for i in refs],
        }
    report = VerificationReport.model_validate(
        {
            "status": "passed",
            "summary": "Checked recovery.",
            "findings": [],
            "affected_paths": [],
            "dependency_paths": ["index.html"],
            "process_ids": ["browser"],
            "acceptance_items": [item],
        }
    )
    actions = {
        "browser": {
            "validation_backend": "playwright_sdk",
            "browser_assertions": len(refs),
            "browser_scenario": {"calls": calls},
        }
    }
    return enforce_behavior_coverage(report, check, actions)


def step(tool, **arguments):
    return {"tool": "browser_" + tool, "arguments": arguments}


def ledger_witness():
    saved = step("verify_saved_json", key="ledger", state="restored")
    return [
        step("download", target="#export"),
        step("corrupt_saved_json", key="ledger", download_step=0),
        step("reload"),
        step("verify_saved_json", key="ledger", state="protected"),
        step("click", target="#choose"),
        step("upload", target="#restore", download_step=0),
        saved,
        step("reload"),
        saved,
    ]


def test_valid_backup_must_be_restored_after_the_fault_and_verified_after_reopen():
    assert assessed(ledger_witness(), [3, 6, 8]).status == "passed"


@pytest.mark.parametrize(
    "variant",
    [
        "complete",
        "no_recheck",
        "late_recheck",
        "wrong_key",
        "wrong_download",
        "script",
        "no_original",
    ],
)
def test_rejected_import_requires_its_own_protection_check_before_retrying_the_real_backup(variant):
    calls = ledger_witness()
    calls[5:5] = [
        step("upload", target="#restore", download_step=0, fixture={"kind": "invalid_json"}),
        step("verify_saved_json", key="ledger", state="protected"),
    ]
    refs = [3, 6, 8, 10]
    if variant == "no_recheck":
        refs.remove(6)
    if variant == "late_recheck":
        calls.insert(6, step("reload"))
        refs = [3, 7, 9, 11]
    if variant == "wrong_key":
        calls[6]["arguments"]["key"] = "some-other-key"
    if variant == "wrong_download":
        calls[4] = step("download", target="#another")
        calls[5]["arguments"]["download_step"] = 4
    if variant == "script":
        calls.insert(6, step("evaluate", function="() => 'ready'"))
        refs = [3, 7, 9, 11]
    if variant == "no_original":
        calls[7]["arguments"]["fixture"] = {"kind": "invalid_json"}
    assert assessed(calls, refs).status == ("passed" if variant == "complete" else "blocked")


@pytest.mark.parametrize(
    "missing", ["fault", "protection", "unchanged_backup", "restored", "reopen", "postcondition"]
)
def test_partial_evidence_cannot_close_backup_recovery(missing):
    calls = ledger_witness()
    refs = [3, 6, 8]
    if missing == "fault":
        calls[1] = step("click", target="#retry")
    elif missing == "protection":
        refs.remove(3)
    elif missing == "unchanged_backup":
        calls[5]["arguments"]["fixture"] = {"kind": "invalid_json"}
    elif missing == "restored":
        refs.remove(6)
    elif missing == "reopen":
        calls[7] = step("click", target="#summary")
    else:
        calls[8] = step("verify_expression", function="() => app.ready", expected=True)
    assert assessed(calls, refs).status == "blocked"


def test_real_backup_interface_cannot_be_waived_by_an_inspection_claim():
    assert assessed(ledger_witness(), [], inspection=True).status == "blocked"


def test_file_controls_alone_do_not_impose_a_local_storage_backend():
    calls = [step("download", target="#export"), step("upload", target="#restore", download_step=0)]
    assert assessed(calls, [], inspection=True).status == "passed"
