"""A redundant rewritten claim cannot invalidate an independently current retained pass."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from zeekagent.domain.verification import AcceptanceEvidence, VerificationReport
from zeekagent.modules.agent.internal.planning.goal_progress import (
    criterion_key,
    retain_obligations,
)


@pytest.mark.parametrize(
    "invalidated",
    [None, "source", "receipt", "capture_policy", "standard_review", "main_review"],
)
async def test_rewritten_passing_claim_reuses_only_the_original_current_independent_evidence(
    invalidated,
):
    requirement = "Saved sales, returns and totals survive a reload."
    original = AcceptanceEvidence(
        criterion_id=criterion_key("acceptance", requirement),
        requirement=requirement,
        status="passed",
        evidence="Observed the complete persisted flow in the original independent execution.",
        dependency_paths=["store.js"],
        process_ids=["original-receipt"],
    )
    previous = VerificationReport(
        status="passed",
        summary="The independent flow passed.",
        findings=[],
        affected_paths=[],
        dependency_paths=["store.js"],
        process_ids=["original-receipt"],
        acceptance_items=[original],
    )
    replacement = original.model_copy(
        update={
            "requirement": "The heading exists.",
            "evidence": "This weaker observation must not replace the original evidence.",
            "dependency_paths": ["index.html"],
            "process_ids": ["unrelated-receipt"],
        }
    )
    current = previous.model_copy(
        update={
            "acceptance_items": [replacement],
            "dependency_paths": ["index.html"],
            "process_ids": ["unrelated-receipt"],
        }
    )
    old_snapshot = {"digest": "before", "capture_config_digest": "policy"}
    snapshot = {
        "digest": "after",
        "capture_config_digest": "changed" if invalidated == "capture_policy" else "policy",
    }
    observed = []

    async def verify_original(entry, snapshot):
        observed.append((deepcopy(entry), deepcopy(snapshot)))
        return invalidated != "receipt"

    backend = SimpleNamespace(
        changed=AsyncMock(return_value=["store.js"] if invalidated == "source" else []),
        evidence_current=AsyncMock(side_effect=verify_original),
    )
    state = {
        "snapshot": snapshot,
        "reports": {
            "acceptance": {"report": current.model_dump(mode="json"), "snapshot": snapshot}
        },
        "goal_obligations": {
            "acceptance": {
                "report": previous.model_dump(mode="json"),
                "snapshot": old_snapshot,
                "policy_strategy": "standard" if invalidated == "standard_review" else "goal",
                "verification_executor": "main" if invalidated == "main_review" else "independent",
            }
        },
    }
    result = await retain_obligations(backend, state)
    report = result["reports"]["acceptance"]["report"]
    expected = "passed" if invalidated is None else "blocked"
    assert report["status"] == expected
    assert len(report["acceptance_items"]) == 1
    item = report["acceptance_items"][0]
    assert item["status"] == expected
    assert item["requirement"] == requirement
    assert item["criterion_id"] == original.criterion_id
    assert item["dependency_paths"] == ["store.js"]
    assert item["process_ids"] == ["original-receipt"]
    if invalidated is None:
        assert item == original.model_dump(mode="json")
    backend.evidence_current.assert_awaited_once()
    validated_entry, validated_snapshot = observed[0]
    assert validated_snapshot == snapshot
    assert validated_entry["report"]["acceptance_items"] == [original.model_dump(mode="json")]
    assert validated_entry["report"]["process_ids"] == ["original-receipt"]
    assert state["reports"]["acceptance"]["report"]["acceptance_items"][0]["requirement"] == (
        "The heading exists."
    )
