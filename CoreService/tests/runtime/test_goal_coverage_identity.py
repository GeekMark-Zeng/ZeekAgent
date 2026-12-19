"""A fixed service obligation retains its identity across report wording changes."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage

from tests.runtime.test_report_receipt_correction import request
from tests.runtime.test_verification_coverage import contract, covered_report
from zeekagent.modules.agent.internal.planning.goal_progress import (
    criterion_key,
    retain_obligations,
)
from zeekagent.modules.agent.internal.verification.coverage_identity import coverage_identities
from zeekagent.modules.agent.internal.verification.verification_output import (
    VerificationOutputFormat,
)


async def test_current_service_coverage_replaces_its_prior_wording_without_duplicate_obligations():
    report, _ = covered_report(contract(goal=True))
    previous = report.model_copy(deep=True)
    for item in previous.acceptance_items:
        item.requirement = "Earlier review wording for " + item.coverage_id
        item.criterion_id = criterion_key("acceptance", item.requirement)
    old_snapshot = {"digest": "before", "capture_config_digest": "config"}
    snapshot = {"digest": "after", "capture_config_digest": "config"}
    backend = SimpleNamespace(changed=AsyncMock(return_value=["core.js"]))
    result = await retain_obligations(
        backend,
        {
            "snapshot": snapshot,
            "reports": {
                "acceptance": {"report": report.model_dump(mode="json"), "snapshot": snapshot}
            },
            "goal_obligations": {
                "acceptance": {
                    "report": previous.model_dump(mode="json"),
                    "snapshot": old_snapshot,
                    "policy_strategy": "goal",
                    "verification_executor": "independent",
                }
            },
        },
    )
    final = result["reports"]["acceptance"]["report"]
    assert final["status"] == "passed"
    assert len(final["acceptance_items"]) == 6
    assert [item["criterion_id"] for item in final["acceptance_items"]] == [
        item.criterion_id for item in previous.acceptance_items
    ]
    assert [item["requirement"] for item in final["acceptance_items"]] == [
        item.requirement for item in previous.acceptance_items
    ]
    assert [item["scenario"] for item in final["acceptance_items"]] == [
        item.scenario.model_dump(mode="json") for item in report.acceptance_items
    ]


async def test_followup_binds_fixed_coverage_before_requesting_any_identity_patch():
    report, _ = covered_report(contract(goal=True))
    original = {
        criterion_key("acceptance", "Prior " + item.coverage_id): "Prior " + item.coverage_id
        for item in report.acceptance_items
    }
    coverage = {
        item.coverage_id: key for item, key in zip(report.acceptance_items, original, strict=True)
    }
    calls = []

    async def handle(actual):
        calls.append(actual)
        value = report.model_dump(mode="json")
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(
        require_items=True,
        required_criteria=original,
        required_coverage=coverage,
    ).awrap_model_call(request(), handle)
    items = result.structured_response["acceptance_items"]
    assert len(calls) == 1
    assert [(item["criterion_id"], item["requirement"]) for item in items] == list(original.items())
    assert [item["scenario"] for item in items] == [
        item.scenario.model_dump(mode="json") for item in report.acceptance_items
    ]


def test_ambiguous_historical_coverage_does_not_pick_a_criterion_or_erase_either():
    items = [
        {"coverage_id": "failure_recovery", "criterion_id": "first"},
        {"coverage_id": "failure_recovery", "criterion_id": "second"},
        {"coverage_id": "entity_identity", "criterion_id": "third"},
    ]
    assert coverage_identities(items) == {"entity_identity": "third"}
    assert [item["criterion_id"] for item in items] == ["first", "second", "third"]
