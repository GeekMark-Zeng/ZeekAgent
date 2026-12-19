"""Redundant criterion bindings may acknowledge existing attribution, never change it."""

from copy import deepcopy

import pytest

from tests.runtime.test_goal_report_identity import follow_up
from zeekagent.adapters.engines.langgraph.verification.goal_criterion_references import (
    GoalCriterionGuard,
)
from zeekagent.domain.verification import VerificationReport


def pending_guard(status="passed"):
    data, criteria = follow_up()
    first, second = list(criteria)
    data["acceptance_items"][0].update(
        criterion_id=first, requirement=criteria[first], status=status
    )
    if status == "failed":
        data.update(status="failed", findings=["The first saved outcome is still lost."])
    guard = GoalCriterionGuard(criteria)
    with pytest.raises(ValueError, match="Identify which retained"):
        guard.check(VerificationReport.model_validate(data))
    return guard, first, second


@pytest.mark.parametrize("status", ["passed", "failed"])
def test_redundant_exact_binding_preserves_facts_and_does_not_prevent_missing_binding(status):
    guard, first, second = pending_guard(status)
    original = guard.original.model_copy(deep=True)
    result = guard.patch(
        {
            "bindings": [
                {"criterion_id": first, "item_index": 0, "evidence_ref": "observation:1"},
                {"criterion_id": second, "item_index": 1, "evidence_ref": "observation:2"},
            ]
        }
    )
    assert result.status == status
    assert len(result.acceptance_items) == 2
    assert result.acceptance_items[0] == original.acceptance_items[0]
    expected = original.acceptance_items[1].model_copy(
        update={
            "criterion_id": second,
            "requirement": guard.required[second],
        }
    )
    assert result.acceptance_items[1] == expected
    assert result.findings == original.findings
    assert result.process_ids == original.process_ids
    assert guard.original == original


@pytest.mark.parametrize(
    "fault", ["other_item", "other_observation", "new_quote", "null", "duplicate"]
)
def test_redundant_binding_cannot_change_a_previously_valid_attribution(fault):
    guard, first, second = pending_guard()
    original = guard.original.model_copy(deep=True)
    redundant = {"criterion_id": first, "item_index": 0, "evidence_ref": "observation:1"}
    if fault == "other_item":
        redundant.update(item_index=1, evidence_ref="observation:2")
    elif fault == "other_observation":
        redundant["evidence_ref"] = "observation:2"
    elif fault == "new_quote":
        redundant["evidence_quote"] = "A fabricated observation."
    elif fault == "null":
        redundant.update(item_index=None, evidence_ref=None)
    bindings = [redundant, {"criterion_id": second, "item_index": 1}]
    if fault == "duplicate":
        bindings.append(deepcopy(redundant))
    with pytest.raises(ValueError):
        guard.patch({"bindings": bindings})
    assert guard.original == original
