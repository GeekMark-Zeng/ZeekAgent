"""The final main report must receive current gate feedback, with bounded recovery."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_intent_pipeline import decision
from tests.runtime.test_primary_collection import outcome
from tests.runtime.test_primary_probe_resolution import failed_probe
from tests.runtime.test_retained_review_handoff import reviewed_task
from tests.runtime.test_verification_advertising import prepared_request
from tests.runtime.test_verification_coverage import contract
from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
    acceptance_revision,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.primary_collection import PrimaryCollection
from zeekagent.adapters.engines.langgraph.verification.primary_review_history import (
    primary_review_history,
)
from zeekagent.adapters.engines.langgraph.verification.primary_verification import (
    PrimaryEvidenceDecision,
    precheck_primary_receipts,
    primary_evidence,
)
from zeekagent.adapters.engines.langgraph.verification.verification_stage import VerificationStage
from zeekagent.adapters.engines.langgraph.verification.verification_tools import (
    advertise_verification_tools,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.verification import VerificationReport, VerificationSettings
from zeekagent.domain.verification_routes import VerificationSubmission
from zeekagent.verification.verification_context import (
    verification_repair_scope,
)


@pytest.mark.parametrize("corrected", [True, False])
@pytest.mark.parametrize("collected_status", ["passed", "blocked"])
async def test_current_rejection_reaches_main_repair_once_and_replaces_stale_feedback(
    execution, tmp_path, monkeypatch, corrected, collected_status
):
    import zeekagent.adapters.engines.langgraph.verification.primary_verification as module

    parent, snapshot, _, _, _, _ = await reviewed_task(execution, tmp_path, monkeypatch)
    submitted = VerificationReport.model_validate(outcome("passed", "file.txt"))
    rejected = submitted.model_copy(deep=True)
    rejected.status = "blocked"
    rejected.summary = "The failure recovery item cites a screenshot instead of an assertion."
    rejected.acceptance_items[0].status = "blocked"
    rejected.acceptance_items[0].evidence = rejected.summary
    repair_states = []

    async def repair(state):
        repair_states.append(state)
        request, source = prepared_request(decision("question"), "write_file", "guide.md", {})
        advertised = await advertise_verification_tools(request, source)
        assert [tool.name for tool in advertised.tools] == ["read_file"]
        if len(repair_states) == 2:
            feedback = state["reports"]["acceptance"]["report"]
            assert feedback["summary"] == rejected.summary
            assert feedback["acceptance_items"][0]["status"] == "blocked"
            assert state["main_finalization"] is True
        return state["messages"]

    collected_pass = PrimaryCollection([], submitted, {"submission": {}})
    collected_blocked = PrimaryCollection([], rejected, None)
    collect = AsyncMock(
        side_effect=[
            collected_pass if collected_status == "passed" else collected_blocked,
            collected_pass if corrected or collected_status == "passed" else collected_blocked,
        ]
    )
    rejected_decision = PrimaryEvidenceDecision(
        reasons=["main_receipts_invalid"], rejected_report=rejected
    )
    admitted = PrimaryEvidenceDecision(evidence={"report": submitted.model_dump(mode="json")})
    decisions = [PrimaryEvidenceDecision(reasons=["no_main_submission"])]
    if collected_status == "passed":
        decisions.extend([rejected_decision, admitted if corrected else rejected_decision])
    elif corrected:
        decisions.append(admitted)
    gate = AsyncMock(side_effect=decisions)
    monkeypatch.setattr(module, "primary_evidence", gate)
    monkeypatch.setattr(parent.journal, "phase", AsyncMock())
    delegate = SimpleNamespace(parent=parent, tasks=None, execute_report=AsyncMock())
    stage = VerificationStage(
        delegate, VerificationSettings(max_repairs=3), repair, collect=collect
    )
    stale = VerificationReport.model_validate(outcome("failed", "file.txt"))
    result = await stage.finalize(
        {
            "snapshot": snapshot,
            "baseline": snapshot,
            "original_paths": ["file.txt"],
            "changed_paths": [],
            "messages": [],
            "repairs": 1,
            "status": "blocked",
            "stabilization": 0,
            "intent": decision("question"),
            "checks": [contract().model_dump(mode="json")],
            "reports": {
                "acceptance": {"report": stale.model_dump(mode="json"), "snapshot": snapshot}
            },
        }
    )
    assert len(repair_states) == 2
    assert collect.await_count == 2
    delegate.execute_report.assert_not_called()
    final = result["reports"]["acceptance"]["report"]
    assert final["status"] == ("passed" if corrected else "blocked")
    if not corrected:
        assert rejected.summary in final["summary"]
        assert final["acceptance_items"][0]["evidence"] == rejected.summary
    assert stage.verification_route["gate_recovery_rounds"] == 1


async def test_primary_gate_preserves_the_exact_current_missing_coverage(
    execution, tmp_path, monkeypatch
):
    parent, snapshot, _, _, _, report, messages = await failed_probe(
        execution, tmp_path, monkeypatch
    )
    report = VerificationReport.model_validate(
        {
            **report.model_dump(mode="json"),
            "acceptance_items": outcome("passed", "file.txt")["acceptance_items"],
        }
    )
    history = await primary_review_history(parent, snapshot)
    envelope = {
        "run_id": parent.run.id,
        "generation": parent.run.generation,
        "config_digest": parent.run.config_digest,
        "invocation_id": parent.observer.invocation_id,
        "acceptance_revision": await acceptance_revision(parent),
        "snapshot": snapshot,
        "submission": {
            "executor": "main",
            "change_scope": "documentation",
            "reason": "Inspect the current evidence.",
            "report": report.model_dump(mode="json"),
        },
    }
    _, before, after = await PipelineSnapshots(parent).difference(snapshot, snapshot)
    intent = decision("question")
    intent.pop("task_constraint")
    result = await primary_evidence(
        parent,
        {
            "messages": messages,
            "intent": {
                **intent,
                "verification_risks": ["data_integrity"],
            },
        },
        snapshot,
        [],
        (before, after),
        reviewed_snapshot=snapshot,
        prior_reports=history,
        submission_envelope=envelope,
    )
    assert result.evidence is None
    assert result.reasons == ["main_receipts_invalid"]
    assert result.rejected_report.status == "blocked"
    assert result.rejected_report.acceptance_items[0] == report.acceptance_items[0]
    missing = result.rejected_report.acceptance_items[1:]
    assert {item.coverage_id for item in missing} == {
        "input_types",
        "entity_identity",
        "relationship_integrity",
        "accepted_transition",
        "failure_recovery",
    }
    assert len(missing) == 5
    assert all(item.status == "blocked" for item in missing)


async def test_submission_precheck_returns_selected_coverage_gaps_inside_repair_scope(
    execution, tmp_path, monkeypatch
):
    parent, snapshot, _, _, _, report = await reviewed_task(execution, tmp_path, monkeypatch)
    report = VerificationReport.model_validate(
        {
            **report.model_dump(mode="json"),
            "acceptance_items": outcome("passed", "file.txt")["acceptance_items"],
        }
    )
    submission = VerificationSubmission(
        executor="main",
        change_scope="documentation",
        reason="Review current evidence.",
        report=report,
    )
    with verification_repair_scope([contract().model_dump(mode="json")]):
        with pytest.raises(ServiceError, match="Missing behavior coverage") as rejected:
            await precheck_primary_receipts(parent, submission, snapshot)
        assert "Entity identities" in rejected.value.message
        assert "failed state-changing operation" in rejected.value.message
    await precheck_primary_receipts(parent, submission, snapshot)
