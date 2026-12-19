"""A service report may correct a citation without displacing an independent judgment."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_intent_pipeline import decision
from tests.runtime.test_primary_collection import outcome
from tests.runtime.test_retained_review_handoff import reviewed_task
from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
    acceptance_revision,
)
from zeekagent.adapters.engines.langgraph.verification.primary_collection import PrimaryCollection
from zeekagent.adapters.engines.langgraph.verification.primary_scope import latest_reviewed_snapshot
from zeekagent.adapters.engines.langgraph.verification.verification_stage import VerificationStage
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.verification import (
    VerificationCheck,
    VerificationReport,
    VerificationSettings,
)
from zeekagent.verification.primary_requirements import (
    missing_primary_requirements,
)


async def close(execution, tmp_path, monkeypatch, *, failure, mode="sim", corrected=False):
    parent, snapshot, pid, _, task, _ = await reviewed_task(execution, tmp_path, monkeypatch)
    parent.configuration = parent.configuration.model_copy(
        update={"harness": HarnessPolicy.select(mode, {}, {}, ())}
    )
    inspection = outcome("passed", "file.txt")
    inspection["acceptance_items"][0].pop("evidence_kind")
    inspection["acceptance_items"][0].update(
        requirement="Echo the current contents of file.txt",
        evidence="The fixed-input check returned copy content.",
    )
    inspection["acceptance_items"][0]["process_ids"] = [pid]
    inspection["process_ids"] = [pid]
    proposal = VerificationReport.model_validate(inspection)
    independent = proposal.model_copy(deep=True)
    independent.findings = ["Check the exact text after reopening."]
    independent.status = "failed"
    independent.acceptance_items[0].status = "failed"
    independent.acceptance_items[0].requirement = "Echo the current contents of file.txt"
    previous = {
        "report": independent.model_dump(mode="json"),
        "snapshot": snapshot,
        "invocation_id": task.invocation_id,
        "verification_executor": "independent",
    }
    first = proposal.model_copy(deep=True)
    if failure == "omitted":
        first.acceptance_items[0].requirement = "Inspect the project folder."
    if failure == "expired":
        first.acceptance_items[0].process_ids = ["process_" + "1" * 32]
        first.process_ids = list(first.acceptance_items[0].process_ids)
    current = first.model_dump(mode="json")
    envelope = {
        "run_id": parent.run.id,
        "generation": parent.run.generation,
        "config_digest": parent.run.config_digest,
        "invocation_id": parent.observer.invocation_id,
        "acceptance_revision": await acceptance_revision(parent),
        "snapshot": snapshot,
        "submission": {
            "executor": "main",
            "change_scope": "localized",
            "reason": "Review",
            "report": current,
        },
    }
    if failure == "foreign":
        envelope["generation"] += 1
    if failure == "new_inputs":
        envelope["snapshot"] = {**snapshot, "digest": "sha256:" + "9" * 64}
    if failure == "blocked":
        first.status = "blocked"
        first.acceptance_items[0].requirement = "Additional independent check"
        first.acceptance_items[0].status = "blocked"
        envelope = None
    calls = []

    async def repair(state):
        calls.append(state)
        return state["messages"]

    second = PrimaryCollection([], first, envelope)
    if corrected:
        second = PrimaryCollection(
            [],
            proposal,
            {
                **envelope,
                "submission": {
                    **envelope["submission"],
                    "report": proposal.model_dump(mode="json"),
                },
            },
        )
    collected = AsyncMock(side_effect=[PrimaryCollection([], first, envelope), second])
    stage = VerificationStage(
        SimpleNamespace(parent=parent, tasks=None),
        VerificationSettings(max_repairs=3),
        repair,
        collect=collected,
    )
    # The latest accepted judgment lives in graph state. Prior generations cannot replace it.
    monkeypatch.setattr(parent.journal, "phase", AsyncMock())
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.verification.primary_review_history.primary_review_history",
        AsyncMock(return_value={}),
    )
    evaluated = decision("question")
    evaluated.pop("task_constraint")
    result = await stage.finalize(
        {
            "snapshot": snapshot,
            "baseline": snapshot,
            "changed_paths": [],
            "original_paths": ["file.txt"],
            "status": "blocked",
            "intent": evaluated,
            "reports": {"acceptance": previous},
            "messages": [],
            "repairs": 0,
            "stabilization": 0,
            "checks": [
                VerificationCheck(
                    name="acceptance", stage="review", instructions="Review current behavior."
                ).model_dump(mode="json")
            ],
        }
    )
    return (
        calls,
        collected.await_count,
        stage.verification_route,
        result["reports"]["acceptance"]["report"],
        snapshot,
        first,
    )


async def test_a_rejected_report_cannot_replace_the_last_independent_finding(
    execution, tmp_path, monkeypatch
):
    calls, _, _, _, snapshot, first = await close(
        execution, tmp_path, monkeypatch, failure="blocked"
    )
    preserved = calls[-1]["reports"]
    assert latest_reviewed_snapshot(preserved) == snapshot
    assert missing_primary_requirements(first, preserved) == [
        "Echo the current contents of file.txt"
    ]
    assert preserved["acceptance"]["verification_executor"] == "main"


@pytest.mark.parametrize(
    "failure,key", [("omitted", "missing_requirements"), ("expired", "unavailable_process_ids")]
)
async def test_concrete_gate_gaps_reach_the_single_existing_recovery(
    execution, tmp_path, monkeypatch, failure, key
):
    calls, attempts, route, final, _, _ = await close(
        execution, tmp_path, monkeypatch, failure=failure
    )
    assert attempts == len(calls) == 2
    assert calls[-1]["primary_execution_gap"][key]
    assert route["gate_recovery_rounds"] == 1
    assert final["status"] != "passed"


@pytest.mark.parametrize("failure", ["omitted", "expired"])
async def test_a_corrected_proposal_must_still_use_the_actual_owned_process(
    execution, tmp_path, monkeypatch, failure
):
    calls, attempts, route, final, _, _ = await close(
        execution, tmp_path, monkeypatch, failure=failure, corrected=True
    )
    assert attempts == len(calls) == 2
    assert route["gate_recovery_rounds"] == 1 and final["status"] == "passed", route
    assert final["process_ids"] == calls[0]["reports"]["acceptance"]["report"]["process_ids"]


@pytest.mark.parametrize(
    "failure,mode", [("foreign", "sim"), ("new_inputs", "sim"), ("omitted", "standard")]
)
async def test_a_scope_rejection_is_not_a_missing_citation_or_an_execution_request(
    execution, tmp_path, monkeypatch, failure, mode
):
    calls, attempts, route, final, _, _ = await close(
        execution, tmp_path, monkeypatch, failure=failure, mode=mode
    )
    assert attempts == len(calls) == 1
    assert route["gate_recovery_rounds"] == 0 and final["status"] != "passed"
