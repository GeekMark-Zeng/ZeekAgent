"""A formal follow-up can correct criterion references without rewriting observed evidence."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import ModelResponse
from langchain.agents.structured_output import AutoStrategy
from langchain_core.messages import AIMessage, HumanMessage

from tests.runtime.test_report_auto_tools import AutomaticModel
from tests.runtime.test_report_receipt_correction import available, corrected_report, request
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.planning.goal_progress import criterion_key
from zeekagent.modules.agent.internal.verification.goal_criterion_references import (
    retained_requirements,
)
from zeekagent.modules.agent.internal.verification.verification_output import (
    VerificationOutputFormat,
)


def follow_up():
    report = corrected_report()
    first = report["acceptance_items"][0]
    second = {
        **first,
        "requirement": "Restored passengers stay aboard",
        "evidence": "Both rescued markers remained.",
    }
    report["acceptance_items"].append(second)
    original = [
        "Preserve completion after immediate reload",
        "Keep both rescued passengers on reload",
    ]
    criteria = {criterion_key("acceptance", item): item for item in original}
    return report, criteria


def assert_unbound_requirement_stays_unverified(result, original, criteria):
    first, second = list(criteria)
    assert result["status"] == "blocked"
    assert result.get("user_answer") is None
    assert result["findings"] == original["findings"]
    assert result["process_ids"] == original["process_ids"]
    observed = result["acceptance_items"][: len(original["acceptance_items"])]
    expected = [dict(item) for item in original["acceptance_items"]]
    expected[0]["criterion_id"] = first
    assert observed == expected
    missing = result["acceptance_items"][-1]
    assert missing["criterion_id"] == second
    assert missing["requirement"] == criteria[second]
    assert missing["status"] == "blocked"
    assert missing["process_ids"] == []
    assert missing["dependency_paths"] == []
    assert len(result["acceptance_items"]) == len(expected) + 1


async def test_mixed_verdict_can_address_existing_requirements_by_id_on_first_submission():
    report, criteria = follow_up()
    keys = list(criteria)
    report.update(status="failed", findings=["The second passenger is lost."])
    for item, key in zip(report["acceptance_items"], keys, strict=True):
        item["requirement"] = key
    report["acceptance_items"][1].update(status="failed", evidence="Only one marker remained.")
    calls = []

    async def handle(actual):
        calls.append(actual)
        contract = actual.response_format.schema_specs[0].json_schema["description"]
        assert all(key in contract and text in contract for key, text in criteria.items())
        return ModelResponse(
            result=[AIMessage(content=json.dumps(report))], structured_response=report
        )

    result = await VerificationOutputFormat(
        receipt_lookup=available, require_items=True, required_criteria=criteria
    ).awrap_model_call(request(), handle)
    items = result.structured_response["acceptance_items"]
    assert [(item["criterion_id"], item["requirement"]) for item in items] == list(criteria.items())
    assert [item["status"] for item in items] == ["passed", "failed"]
    assert len(calls) == 1


async def test_partial_report_can_correct_a_misbound_observation_without_changing_verdicts():
    report, criteria = follow_up()
    first, second = criteria
    observed, blocked = report["acceptance_items"]
    report.update(status="blocked", user_answer=None)
    observed.update(criterion_id=first, requirement="The board remained after reloading.")
    blocked.update(criterion_id=second, requirement=criteria[second], status="blocked")
    calls = []

    async def handle(actual):
        calls.append(actual)
        candidate = (
            report
            if len(calls) == 1
            else {
                "bindings": [
                    {
                        "criterion_id": first,
                        "item_index": 0,
                        "evidence_ref": "observation:1",
                    }
                ]
            }
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(candidate))], structured_response=candidate
        )

    result = (
        await VerificationOutputFormat(
            receipt_lookup=available, require_items=True, required_criteria=criteria
        ).awrap_model_call(request(), handle)
    ).structured_response
    assert len(calls) == 2
    assert result["status"] == "blocked" and result.get("user_answer") is None
    actual = result["acceptance_items"]
    assert actual[0] == {**observed, "requirement": criteria[first]}
    assert actual[1] == blocked


@pytest.mark.parametrize("quote_is_real", [True, False])
async def test_shared_observation_requires_explicit_current_evidence_for_each_original(
    quote_is_real,
):
    report, criteria = follow_up()
    first, second = list(criteria)
    item = report["acceptance_items"][0]
    item["evidence"] = "The completed board and both rescued passengers remained after reload."
    report["acceptance_items"] = [item]
    quote = (
        "both rescued passengers remained after reload"
        if quote_is_real
        else "Two survivors in storage"
    )
    calls = []

    async def handle(actual):
        calls.append(actual)
        if len(calls) == 1:
            value = report
        else:
            assert [tool["function"]["name"] for tool in actual.tools] == ["GoalCriterionPatch"]
            value = {
                "bindings": [{"criterion_id": second, "item_index": 0, "evidence_quote": quote}]
            }
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    operation = VerificationOutputFormat(
        receipt_lookup=available, require_items=True, required_criteria=criteria
    ).awrap_model_call(request(), handle)
    if not quote_is_real:
        assert_unbound_requirement_stays_unverified(
            (await operation).structured_response, report, criteria
        )
        assert len(calls) == 3
        return
    result = (await operation).structured_response
    assert result["status"] == "passed"
    assert [row["criterion_id"] for row in result["acceptance_items"]] == [first, second]
    assert [row["requirement"] for row in result["acceptance_items"]] == list(criteria.values())
    assert all(row["evidence"] == item["evidence"] for row in result["acceptance_items"])
    assert all(row["process_ids"] == item["process_ids"] for row in result["acceptance_items"])
    assert len(calls) == 2


@pytest.mark.parametrize("reference", ["observation:1", "observation:2", "observation:999"])
async def test_shared_observation_can_select_its_exact_service_reference(reference):
    report, criteria = follow_up()
    item = report["acceptance_items"][0]
    item["evidence"] = "The completed board and both rescued passengers remained after reload."
    report["acceptance_items"] = [item]
    calls = []

    async def handle(actual):
        calls.append(actual)
        value = (
            report
            if len(calls) == 1
            else {
                "bindings": [
                    {"criterion_id": list(criteria)[1], "item_index": 0, "evidence_ref": reference}
                ]
            }
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    operation = VerificationOutputFormat(
        receipt_lookup=available, require_items=True, required_criteria=criteria
    ).awrap_model_call(request(), handle)
    if reference != "observation:1":
        assert_unbound_requirement_stays_unverified(
            (await operation).structured_response, report, criteria
        )
        assert len(calls) == 3
        return
    result = (await operation).structured_response
    assert result["status"] == "passed"
    assert [row["criterion_id"] for row in result["acceptance_items"]] == list(criteria)
    assert all(row["evidence"] == item["evidence"] for row in result["acceptance_items"])
    assert all(row["process_ids"] == item["process_ids"] for row in result["acceptance_items"])
    assert len(calls) == 2


async def test_sharing_an_observation_does_not_duplicate_its_service_coverage_identity():
    report, criteria = follow_up()
    item = report["acceptance_items"][0]
    item.update(coverage_id="failure_recovery", evidence="The board and both passengers remain.")
    report["acceptance_items"] = [item]
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = (
            report
            if calls == 1
            else {
                "bindings": [
                    {
                        "criterion_id": list(criteria)[1],
                        "item_index": 0,
                        "evidence_quote": "both passengers remain",
                    }
                ]
            }
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = (
        await VerificationOutputFormat(
            receipt_lookup=available, require_items=True, required_criteria=criteria
        ).awrap_model_call(request(), handle)
    ).structured_response
    assert [row.get("coverage_id") for row in result["acceptance_items"]] == [
        "failure_recovery",
        None,
    ]
    assert [row["requirement"] for row in result["acceptance_items"]] == list(criteria.values())
    assert all(row["evidence"] == item["evidence"] for row in result["acceptance_items"])
    assert calls == 2


async def test_receipt_and_identity_share_two_native_report_only_corrections_in_one_invocation():
    first, criteria = follow_up()
    first["acceptance_items"][0]["process_ids"].append("failed-probe")
    second_id = list(criteria)[1]
    results = [
        ("VerificationReport", first),
        (
            "ReceiptCitationPatch",
            {"replacements": [{"unavailable_id": "failed-probe", "process_ids": []}]},
        ),
        ("GoalCriterionPatch", {"bindings": [{"criterion_id": second_id, "item_index": 1}]}),
    ]
    model = AutomaticModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": name, "args": value, "id": name}])
            for name, value in results
        ],
        profile={"tool_calling": True, "structured_output": False},
        metadata={"zeek_capabilities": {"native_schema": False, "forced_tools": False}},
    )
    result = await create_agent(
        model,
        response_format=AutoStrategy(VerificationReport),
        middleware=[
            VerificationOutputFormat(
                receipt_lookup=available, require_items=True, required_criteria=criteria
            )
        ],
    ).ainvoke({"messages": [HumanMessage(content="Report the current observations.")]})
    report = result["structured_response"]
    assert report["status"] == "passed"
    assert report["acceptance_items"][0]["process_ids"] == ["process-browser"]
    assert report["acceptance_items"][1]["requirement"] == criteria[second_id]
    assert [len(binding["tools"]) for binding in model.bindings] == [1, 1, 1]


@pytest.mark.parametrize("use_exact_text", [True, False])
async def test_follow_up_binds_original_requirement_only_to_confirmed_evidence(use_exact_text):
    report, criteria = follow_up()
    identifiers = list(criteria)
    if use_exact_text:
        report["acceptance_items"][1]["requirement"] = criteria[identifiers[1]]
    calls = []

    async def handle(actual):
        calls.append(actual)
        if len(calls) == 1:
            value = report
        else:
            assert [tool["function"]["name"] for tool in actual.tools] == ["GoalCriterionPatch"]
            assert any(identifiers[1] in message.text for message in actual.messages)
            value = {"bindings": [{"criterion_id": identifiers[1], "item_index": 1}]}
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(
        receipt_lookup=available, require_items=True, required_criteria=criteria
    ).awrap_model_call(request(), handle)
    expected = [
        {**item, "criterion_id": key, "requirement": criteria[key]}
        for key, item in zip(identifiers, report["acceptance_items"], strict=True)
    ]
    assert result.structured_response == {**report, "acceptance_items": expected}
    assert len(calls) == (1 if use_exact_text else 2)


async def test_follow_up_cannot_relabel_an_already_accounted_item_or_invent_evidence():
    report, criteria = follow_up()
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = (
            report
            if calls == 1
            else {"bindings": [{"criterion_id": list(criteria)[1], "item_index": 0}]}
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(
        receipt_lookup=available, require_items=True, required_criteria=criteria
    ).awrap_model_call(request(), handle)
    assert_unbound_requirement_stays_unverified(result.structured_response, report, criteria)
    assert calls == 3


async def test_unmatched_evidence_can_be_reported_without_retrying_or_claiming_a_pass():
    report, criteria = follow_up()
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = (
            report
            if calls == 1
            else {"bindings": [{"criterion_id": list(criteria)[1], "item_index": None}]}
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(
        receipt_lookup=available, require_items=True, required_criteria=criteria
    ).awrap_model_call(request(), handle)
    assert result.structured_response["status"] == "blocked"
    assert not result.structured_response.get("user_answer")
    assert result.structured_response["process_ids"] == report["process_ids"]
    assert calls == 2


@pytest.mark.parametrize(
    "source", ["inline", "module", "spill", "not_granted", "foreign", "coordinator"]
)
async def test_retained_references_come_only_from_the_admitted_formal_review(source):
    report, criteria = follow_up()
    for item, (key, text) in zip(report["acceptance_items"], criteria.items(), strict=True):
        item.update(criterion_id=key, requirement=text)
    report["acceptance_items"][0]["coverage_id"] = "entity_identity"
    report["acceptance_items"][1]["coverage_id"] = "failure_recovery"
    review = {
        "review_mode": "follow_up",
        "previous_report": report,
        "unchanged_acceptance_items": report["acceptance_items"][:1],
    }
    metadata = SimpleNamespace(
        digest="digest",
        origin={
            "kind": "context",
            "run_id": "other" if source == "foreign" else "run",
            "purpose": "tool_input",
        },
    )
    artifacts = SimpleNamespace(
        get=AsyncMock(return_value=metadata),
        content=AsyncMock(return_value=(metadata, json.dumps(review).encode())),
    )
    if source in {"spill", "not_granted", "foreign"}:
        review.pop("previous_report")
        review.update(
            previous_report_available=True, details_artifact_id="artifact", details_digest="digest"
        )
    task = AgentTask.model_validate(
        {
            "id": "task",
            "run_id": "run",
            "development_id": "dev",
            "generation": 1,
            "logical_key": "check",
            "managed_by": "coordinator" if source == "coordinator" else "verification",
            "verification_strategy": "goal",
            "contract": {
                "title": "acceptance",
                "purpose": "verification",
                "task": "Recheck the repaired game",
                "context": json.dumps({"review": review} if source == "module" else review),
                "acceptance_criteria": ["A working game"],
                "input_artifact_ids": [] if source == "not_granted" else ["artifact"],
            },
        }
    )
    result = await retained_requirements(task, artifacts)
    expected = list(criteria.items())[1:]
    assert result.requirements == (
        dict(expected) if source in {"inline", "module", "spill"} else {}
    )
    assert result.coverage == (
        {"failure_recovery": expected[0][0]} if source in {"inline", "module", "spill"} else {}
    )
    assert artifacts.content.await_count == int(source == "spill")
