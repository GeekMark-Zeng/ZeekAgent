"""A workspace may substantiate one original assignment with several current observations."""

import json
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_goal_report_identity import follow_up
from zeekagent.adapters.engines.langgraph.verification.assigned_observation_parts import (
    assigned_review_context,
)
from zeekagent.adapters.engines.langgraph.verification.goal_criterion_references import (
    GoalCriterionGuard,
    presented_review_context,
    retained_requirements,
)
from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.verification import VerificationReport


def test_abbreviated_original_cannot_be_proven_by_quoting_only_its_display_label():
    complete = AssignedOutcome("input", 0, 4, "Read")
    long = AssignedOutcome("input", 5, 3205, "Compare both directions. " * 128)
    assert long.text != long.label
    context = {"snapshot": "frozen"}
    bound = assigned_review_context(json.dumps(context), context, [complete, long])
    assert json.loads(bound) == {**context, "assigned_original_ids": [complete.criterion_id]}


@pytest.mark.parametrize("origin", ["host", "unmanaged", "missing", "malformed"])
async def test_only_declared_originals_of_managed_reviews_are_composable(origin):
    _, criteria = follow_up()
    key = next(iter(criteria))
    context = {"assigned_original_ids": [key, "criterion:" + "9" * 64]}
    if origin == "missing":
        context = {}
    if origin == "malformed":
        context = {"assigned_original_ids": None}
    task = AgentTask.model_validate(
        {
            "id": "review",
            "run_id": "run",
            "development_id": "dev",
            "generation": 1,
            "logical_key": "check",
            "managed_by": "coordinator" if origin == "unmanaged" else "verification",
            "verification_strategy": "goal",
            "contract": {
                "title": "Acceptance",
                "purpose": "verification",
                "task": "Review the current work.",
                "acceptance_criteria": [key + "\n" + criteria[key]],
                "context": json.dumps(context),
            },
        }
    )
    retained = await retained_requirements(task, AsyncMock())
    assert retained.assigned == ({key} if origin == "host" else set())


def test_assignment_context_keeps_host_only_binding_ids_out_of_the_reviewers_slot_table():
    host_id = "criterion:" + "a" * 64
    snapshot = {"after": {"digest": "fixed"}, "change_paths": ["booking.py"]}
    original = json.dumps({**snapshot, "assigned_original_ids": [host_id]})
    assert json.loads(presented_review_context(original, formal=True)) == snapshot
    assert presented_review_context(original, formal=False) == original
    plain = "Read the original text."
    assert presented_review_context(plain, formal=True) == plain


@pytest.mark.parametrize("fault", [None, "reference", "omission", "fabricated", "native", "failed"])
def test_combined_source_requires_full_original_text_and_keeps_observed_verdicts(fault):
    data, original_criteria = follow_up()
    rows = data["acceptance_items"]
    sentences = ["Exercise the real CLI.", "Document its consistency guarantees."]
    criterion = next(iter(original_criteria))
    required = {criterion: " ".join(sentences)}
    for row in rows:
        row.pop("criterion_id", None)
        row.update(dependency_paths=["app.py"], process_ids=["process-real"])
    rows[0].update(evidence="The real command reopened balance 4.", requirement="Reopen balance")
    rows[1].update(
        evidence="The README describes the atomic transaction.", requirement="Read the README"
    )
    data.update(process_ids=["process-real"], dependency_paths=["app.py"])
    if fault == "failed":
        rows[0]["status"] = "failed"
        data.update(status="failed", user_answer=None, findings=["Incorrect balance."])
    guard = GoalCriterionGuard(
        required, assigned=frozenset() if fault == "native" else frozenset(required)
    )
    with pytest.raises(ValueError, match="Identify which retained"):
        guard.check(VerificationReport.model_validate(data))
    parts = [
        {
            "source_quote": s,
            "evidence_ref": f"observation:{i + 1}",
            "evidence_quote": rows[i]["evidence"],
        }
        for i, s in enumerate(sentences)
    ]
    if fault == "omission":
        parts[1]["source_quote"] = "its consistency guarantees."
    if fault == "fabricated":
        parts[0]["evidence_quote"] = "All balances always pass."
    if fault == "reference":
        for part in parts:
            part.pop("evidence_quote")
    patch = {"bindings": [{"criterion_id": criterion, "item_index": None, "parts": parts}]}
    if fault in {"omission", "fabricated", "native"}:
        with pytest.raises(ValueError):
            guard.patch(patch)
        return
    result = guard.patch(patch)
    assert result.acceptance_items[:-1] == guard.original.acceptance_items
    merged = result.acceptance_items[-1]
    assert merged.criterion_id == criterion and merged.requirement == required[criterion]
    assert merged.status == result.status == ("failed" if fault == "failed" else "passed")
    assert merged.process_ids == ["process-real"] and merged.dependency_paths == ["app.py"]
    assert all(row["evidence"] in merged.evidence for row in rows)
