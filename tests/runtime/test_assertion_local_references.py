"""Assertion repair uses exact local aliases without expanding evidence ownership."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from tests.runtime.test_assertion_citation_repair import original_report
from zeekagent.adapters.engines.langgraph.verification.report_assertion_patch import (
    ReportAssertionGuard,
)
from zeekagent.domain.verification import VerificationReport


def pending_report(*, status="passed"):
    candidate = original_report()
    candidate["status"] = candidate["acceptance_items"][0]["status"] = status
    if status == "failed":
        candidate["findings"] = ["The recorded recovery changed committed bytes."]
    guard = ReportAssertionGuard()
    with pytest.raises(ValidationError) as invalid:
        VerificationReport.model_validate(candidate)
    assert guard.capture(candidate, invalid.value)
    return candidate, guard


def patch(reference, *, index=1):
    return {"replacements": [{"item_index": 0, "assertion_index": index, "reference": reference}]}


@pytest.mark.parametrize("status", ["passed", "failed"])
def test_local_assertion_alias_restores_exact_receipt_and_preserves_report_facts(status):
    original, guard = pending_report(status=status)
    preserved = deepcopy(original)
    context = guard.context()
    alias = next(key for key, value in context["references"].items() if value == "process-tests")
    assert alias in context["sites"][0]["allowed_process_references"]
    corrected = {"process_id": alias, "test_path": "tests/storage.py", "test_name": "save recovery"}
    result = guard.patch(patch(corrected))
    expected = deepcopy(original)
    expected["acceptance_items"][0]["scenario"]["assertions"][1] = {
        **corrected,
        "process_id": "process-tests",
        "browser_step": None,
    }
    assert result.model_dump() == VerificationReport.model_validate(expected).model_dump()
    assert original == preserved


@pytest.mark.parametrize("identifier", ["receipt:999", "process-test?", "process-foreign"])
def test_unknown_assertion_alias_or_misspelling_cannot_be_guessed(identifier):
    original, guard = pending_report()
    preserved = deepcopy(original)
    context = guard.context()
    with pytest.raises(ValueError):
        guard.patch(patch({"process_id": identifier, "browser_step": 3}))
    assert guard.context() == context
    assert original == preserved


def test_known_alias_cannot_borrow_another_items_receipt():
    original = original_report()
    second = deepcopy(original["acceptance_items"][0])
    second["process_ids"] = ["process-other"]
    second["scenario"]["assertions"] = [{"process_id": "process-other", "browser_step": 4}]
    original["acceptance_items"].append(second)
    guard = ReportAssertionGuard()
    with pytest.raises(ValidationError) as invalid:
        VerificationReport.model_validate(original)
    assert guard.capture(original, invalid.value)
    context = guard.context()
    alias = next(key for key, value in context["references"].items() if value == "process-other")
    assert alias not in context["sites"][0]["allowed_process_references"]
    with pytest.raises(ValueError, match="borrow"):
        guard.patch(patch({"process_id": alias, "browser_step": 4}))


def test_alias_cannot_reassign_an_existing_valid_assertion():
    _, guard = pending_report()
    alias = next(iter(guard.context()["references"]))
    with pytest.raises(ValueError, match="valid sites cannot change"):
        guard.patch(patch({"process_id": alias, "browser_step": 9}, index=0))
