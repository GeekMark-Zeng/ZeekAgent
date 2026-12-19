"""An actionable defect on one item cannot erase supported observations on others."""

import json
from copy import deepcopy

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage

from tests.runtime.test_evidence_index import FULL, PID, SNAPSHOT, command, report
from tests.runtime.test_report_receipt_correction import request
from zeekagent.modules.agent.internal.planning.goal_progress import criterion_key
from zeekagent.modules.agent.internal.verification.evidence_index import EvidenceIndex
from zeekagent.modules.agent.internal.verification.verification_output import (
    VerificationOutputFormat,
)


async def mixed_review(verdict, *, repair="supported", compact=True):
    index = EvidenceIndex.from_receipts({PID: command()}, SNAPSHOT)
    (code,) = index.references
    value = report(code)
    item = value["acceptance_items"][0]
    coverage = deepcopy(item)
    coverage.update(coverage_id="failure_recovery", requirement="Keep committed writes.")
    description = item.pop("scenario")
    item.update(
        process_ids=[PID],
        evidence=description.pop("observed"),
        dependency_paths=value["dependency_paths"],
    )
    description.pop("assertions")
    value.update(
        status=verdict,
        summary="Reload succeeded. The race is unresolved.",
        findings=["The race has no reliable synchronization."],
        process_ids=[PID],
    )
    missing = {
        "status": verdict,
        "evidence": "The writers could have run sequentially.",
        "requirement": "Exercise concurrent writes.",
        "process_ids": [PID],
        "dependency_paths": list(item["dependency_paths"]),
    }
    value["acceptance_items"].extend([missing, coverage])
    labels = [item["requirement"], missing["requirement"], "Reload the entry. Race two writers."]
    required = {criterion_key("acceptance", label): label for label in labels}
    first, second, assignment = required
    calls = []

    async def known(ids, passing=False):
        return ids & {PID}

    async def handle(actual):
        calls.append(actual)
        if len(calls) == 1:
            reply = deepcopy(value)
        elif actual.tools[0]["function"]["name"] == "GoalCriterionPatch":
            reply = {"bindings": [{"criterion_id": assignment, "item_index": None}]}
        else:
            binding = {"item_index": 0, "scenario_index": 0, "assertion_ids": [code]}
            if repair == "foreign":
                binding["assertion_ids"] = ["E000000000000"]
            if repair == "declined":
                binding.update(scenario_index=None, assertion_ids=[])
            reply = {"scenarios": [description], "bindings": [binding]}
        return ModelResponse(
            result=[AIMessage(content=json.dumps(reply))], structured_response=reply
        )

    fmt = VerificationOutputFormat(
        require_items=True,
        receipt_lookup=known,
        evidence_index=index,
        required_criteria=required,
        assigned_criteria=frozenset({assignment}),
        execution_minimums={first: 1, second: 1},
        compact_sim=compact,
    )
    result = await fmt.awrap_model_call(request(), handle)
    return result.structured_response, calls, value


@pytest.mark.parametrize("verdict", ["blocked", "failed"])
async def test_one_narrow_scenario_correction_preserves_the_unresolved_report(verdict):
    data, calls, original = await mixed_review(verdict)
    assert len(calls) == 2
    (tool,) = calls[1].tools
    assert tool["function"]["name"] == "ObservationScenarioPatch"
    binding = tool["function"]["parameters"]["$defs"]["ScenarioBinding"]
    assert binding["properties"]["item_index"]["enum"] == [0]
    assert data["status"] == verdict and data["findings"] == original["findings"]
    first, unresolved, coverage = data["acceptance_items"]
    assert first["status"] == "passed"
    assert first["scenario"]["assertions"] == [{**FULL, "browser_step": None}]
    assert first["scenario"]["observed"] == original["acceptance_items"][0]["evidence"]
    assert unresolved["status"] == verdict and not unresolved.get("scenario")
    assert coverage["coverage_id"] == "failure_recovery"
    assert not coverage.get("criterion_id")


@pytest.mark.parametrize("repair", ["declined", "foreign"])
async def test_unproved_partial_patch_cannot_upgrade_a_verdict_or_rewrite_a_finding(repair):
    data, calls, original = await mixed_review("failed", repair=repair)
    assert len(calls) == (2 if repair == "declined" else 3)
    assert data["status"] == "failed" and data["findings"] == original["findings"]
    first, unresolved, _ = data["acceptance_items"]
    assert first["status"] == "blocked" and not first.get("scenario")
    assert (
        unresolved["status"] == "failed"
        and unresolved["evidence"] == original["acceptance_items"][1]["evidence"]
    )


async def test_legacy_partial_review_preserves_its_existing_correction_contract():
    data, calls, _ = await mixed_review("blocked", compact=False)
    assert len(calls) == 2 and data["status"] == "blocked"
    assert calls[1].tools[0]["function"]["name"] == "GoalCriterionPatch"
