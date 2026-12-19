"""Repair missing scenario fields without recreating a report or its citations."""

import json
from copy import deepcopy

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import ModelResponse
from langchain.agents.structured_output import AutoStrategy
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from tests.runtime.test_goal_report_identity import follow_up
from tests.runtime.test_report_auto_tools import AutomaticModel
from tests.runtime.test_report_receipt_correction import available, request, result_report
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.planning.goal_progress import criterion_key
from zeekagent.modules.agent.internal.verification.evidence_index import EvidenceIndex
from zeekagent.modules.agent.internal.verification.goal_criterion_references import (
    presented_criterion,
)
from zeekagent.modules.agent.internal.verification.verification_output import (
    VerificationOutputFormat,
)


def test_frozen_authoring_schema_only_advertises_issued_local_slots_and_keeps_exact_labels():
    report, criteria = observed()
    fmt = VerificationOutputFormat(
        require_items=True, required_criteria=criteria, compact_criteria=True
    )
    wire = fmt.schema["$defs"]["AcceptanceEvidence"]["properties"]["criterion_id"]
    assert set(wire["enum"]) == {"criterion:1", "criterion:2"}
    assert all(key not in fmt.schema["description"] for key in criteria)
    assert all(label in fmt.schema["description"] for label in criteria.values())
    for item, key in zip(report["acceptance_items"], criteria, strict=True):
        item.pop("assertions", None)
        item.pop("requirement")
        item["criterion_id"] = f"criterion:{sorted(criteria).index(key) + 1}"
    restored = fmt.validate_report(report)
    assert [(i.criterion_id, i.requirement) for i in restored.acceptance_items] == list(
        criteria.items()
    )
    assert restored.process_ids == report["process_ids"]


def test_exact_frozen_requirement_keeps_its_own_identity_when_a_local_slot_is_mistyped():
    report, criteria = observed()
    first, second = criteria
    item = report["acceptance_items"][1]
    item["criterion_id"] = f"criterion:{sorted(criteria).index(first) + 1}"
    report["acceptance_items"] = [item]
    restored = VerificationOutputFormat(
        require_items=True, required_criteria=criteria, compact_criteria=True
    ).validate_report(report)
    (resolved,) = restored.acceptance_items
    assert resolved.criterion_id == second and resolved.requirement == criteria[second]
    assert resolved.evidence == item["evidence"] and resolved.process_ids == item["process_ids"]


@pytest.mark.parametrize("formal", [True, False])
def test_only_a_formal_assignments_machine_owned_identifier_is_hidden(formal):
    name = "Keep both visible controls usable."
    original = criterion_key("acceptance", name) + "\n" + name
    assert presented_criterion(3, original, formal) == (
        "Required: " + name if formal else "criterion-3: " + original
    )
    assert presented_criterion(4, name, formal) == "criterion-4: " + name


async def test_canonical_legacy_report_still_crosses_the_compact_coordination_recovery():
    original, criteria = observed()
    for item, (key, wording) in zip(original["acceptance_items"], criteria.items(), strict=True):
        item.pop("assertions", None)
        item.update(criterion_id=key, requirement=wording)
    message = AIMessage(
        content="",
        tool_calls=[{"name": "report_agent_blocked", "id": "legacy-channel", "args": original}],
    )

    async def answer(actual):
        return ModelResponse(result=[message])

    result = await VerificationOutputFormat(
        require_items=True,
        required_criteria=criteria,
        compact_criteria=True,
        receipt_lookup=available,
    ).awrap_model_call(request(), answer)
    assert result.structured_response == original
    assert result.result[0] == message
    assert isinstance(result.result[-1], ToolMessage)
    assert result.result[-1].tool_call_id == "legacy-channel"


def test_compact_channel_recovery_still_requires_a_complete_native_answer():
    original, criteria = observed()
    for item, (key, wording) in zip(original["acceptance_items"], criteria.items(), strict=True):
        item.pop("assertions", None)
        item.update(criterion_id=key, requirement=wording)
    original.pop("user_answer")
    message = AIMessage(
        content="",
        tool_calls=[{"name": "report_agent_blocked", "id": "incomplete", "args": original}],
    )
    fmt = VerificationOutputFormat(
        require_items=True, required_criteria=criteria, compact_criteria=True
    )
    assert fmt.recovered_completion(message) is None


def observed():
    report, _ = follow_up()
    items = report["acceptance_items"]
    texts = [
        "Reopen both saved fields. [Viewport: narrow, at most 480 CSS px.]",
        "Keep the receipt.",
    ]
    criteria = {criterion_key("acceptance", t): t for t in texts}
    first, second = criteria
    items[0].update(
        criterion_id=first[:-3],
        requirement=texts[0].replace(" [Viewport:", "[Viewport:"),
        assertions=[
            {
                "process_id": "process-browser",
                "browser_step": 3,
                "test_path": None,
                "test_name": None,
            }
        ],
    )
    items[1].update(criterion_id=second, requirement=texts[1])
    return report, criteria


def story():
    return {
        "given": "Two saved fields were edited in the narrow viewport.",
        "when": "Commit both values and reload the same entry.",
        "then": "Both edited values must remain after reload.",
        "oracle": "The user's persistence requirement applies to both values.",
    }


async def missing_scenario(ids, minimum=1):
    original = result_report()
    item = original["acceptance_items"][0]
    item.update(process_ids=["process-tests"], dependency_paths=["test_store.py"])
    item["evidence"] = "test_store.test_reload confirmed the saved fields after reloading."
    key = criterion_key("acceptance", item["requirement"])
    known = {
        "process_id": "process-tests",
        "browser_step": None,
        "test_name": "test_store.test_reload",
        "test_path": "test_store.py",
    }
    refs = {
        "E111111111111": known,
        "E222222222222": {**known, "process_id": "process-browser"},
        "E333333333333": {**known, "test_path": "other.py"},
        "E444444444444": {**known, "test_name": "test_store.test_invalid"},
    }
    fmt = VerificationOutputFormat(
        require_items=True,
        required_criteria={key: item["requirement"]},
        receipt_lookup=available,
        evidence_index=EvidenceIndex.from_metadata(refs),
        execution_minimums={key: minimum},
    )
    calls = []

    async def handle(actual):
        calls.append(actual)
        value = (
            original
            if len(calls) == 1
            else {
                "scenarios": [story()],
                "bindings": [{"item_index": 0, "scenario_index": 0, "assertion_ids": ids}],
            }
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await fmt.awrap_model_call(request(), handle)
    return result.structured_response, calls, item, known


async def test_missing_execution_scenario_is_repaired_only_from_issued_item_receipts():
    value, calls, item, known = await missing_scenario(["E111111111111"])
    assert len(calls) == 2
    assert [tool["function"]["name"] for tool in calls[1].tools] == ["ObservationScenarioPatch"]
    context = next(m.text for m in calls[1].messages if "allowed_assertion_ids" in m.text)
    assert "E111111111111" in context and "E222222222222" not in context
    assert "E333333333333" not in context
    (row,) = value["acceptance_items"]
    assert row["scenario"] == {**story(), "observed": item["evidence"], "assertions": [known]}
    assert row["process_ids"] == item["process_ids"]


@pytest.mark.parametrize(
    "ids,minimum",
    [(["E222222222222"], 1), (["E333333333333"], 1), (["E111111111111"] * 2, 2), ([], 1)],
)
async def test_unproven_scenario_stays_blocked_after_bounded_corrections(ids, minimum):
    value, calls, _, _ = await missing_scenario(ids, minimum)
    assert len(calls) == 3
    assert value["status"] == "blocked"
    assert value["acceptance_items"][0]["status"] == "blocked"


async def submit(original, criteria, correction):
    called = []

    async def handle(actual):
        called.append(actual)
        value = original if len(called) == 1 else correction
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(
        require_items=True, receipt_lookup=available, required_criteria=criteria
    ).awrap_model_call(request(), handle)
    return result.structured_response, called


async def test_fill_only_the_missing_scenario_and_bind_unchanged_native_assertions():
    original, criteria = observed()
    untouched = deepcopy(original)
    value, calls = await submit(
        original,
        criteria,
        {"scenarios": [story()], "bindings": [{"item_index": 0, "scenario_index": 0}]},
    )
    assert len(calls) == 2
    assert [tool["function"]["name"] for tool in calls[1].tools] == ["ObservationScenarioPatch"]
    assert value["status"] == "passed"
    first, second = value["acceptance_items"]
    assert (first["criterion_id"], first["requirement"]) == next(iter(criteria.items()))
    assert first["evidence"] == original["acceptance_items"][0]["evidence"]
    assert first["scenario"] == {
        **story(),
        "observed": first["evidence"],
        "assertions": original["acceptance_items"][0]["assertions"],
    }
    assert second == original["acceptance_items"][1]
    assert value["process_ids"] == original["process_ids"] and original == untouched


async def test_native_graph_acknowledges_a_scenario_patch_without_dispatching_it_as_a_tool():
    original, criteria = observed()
    calls = [
        ("VerificationReport", original),
        (
            "ObservationScenarioPatch",
            {"scenarios": [story()], "bindings": [{"item_index": 0, "scenario_index": 0}]},
        ),
    ]
    model = AutomaticModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": k, "args": v, "id": k}]) for k, v in calls
        ],
        profile={"tool_calling": True, "structured_output": False},
        metadata={"zeek_capabilities": {"native_schema": False, "forced_tools": False}},
    )
    state = await create_agent(
        model,
        response_format=AutoStrategy(VerificationReport),
        middleware=[
            VerificationOutputFormat(
                require_items=True,
                required_criteria=criteria,
                compact_criteria=True,
                receipt_lookup=available,
            )
        ],
    ).ainvoke({"messages": [HumanMessage(content="Report the current observations.")]})
    assert state["structured_response"]["status"] == "passed"
    assert state["structured_response"]["acceptance_items"][0]["criterion_id"] == next(
        iter(criteria)
    )
    assert [len(binding["tools"]) for binding in model.bindings] == [1, 1]
    acknowledgments = [
        m
        for m in state["messages"]
        if isinstance(m, ToolMessage) and m.tool_call_id == "ObservationScenarioPatch"
    ]
    assert len(acknowledgments) == 1 and acknowledgments[0].status == "success"


async def test_wrong_channel_and_flat_assertions_retain_the_observed_failed_verdict():
    original, criteria = observed()
    original.update(
        status="failed", user_answer=None, findings=["The second saved field was lost."]
    )
    original["acceptance_items"][1]["status"] = "failed"
    calls = [
        ("report_agent_blocked", original),
        (
            "ObservationScenarioPatch",
            {
                "scenarios": [story()],
                "bindings": [{"item_index": 0, "scenario_index": 0}],
            },
        ),
    ]
    model = AutomaticModel(
        responses=[
            AIMessage(content="", tool_calls=[{"name": k, "args": v, "id": k}]) for k, v in calls
        ],
        profile={"tool_calling": True, "structured_output": False},
        metadata={"zeek_capabilities": {"native_schema": False, "forced_tools": False}},
    )
    interruptions = []

    def report_agent_blocked(message: str = "") -> str:
        """Ask a specific coordinator question during investigation."""
        interruptions.append(message)
        return "The coordinator received a question."

    graph = create_agent(
        model,
        tools=[report_agent_blocked],
        response_format=AutoStrategy(VerificationReport),
        middleware=[
            VerificationOutputFormat(
                require_items=True,
                required_criteria=criteria,
                compact_criteria=True,
                receipt_lookup=available,
                managed_review_handoff=True,
            )
        ],
    )
    state = await graph.ainvoke(
        {"messages": [HumanMessage(content="Verify the current delivery.")]},
        config={"recursion_limit": 6},
    )
    result = state["structured_response"]
    assert result["status"] == "failed" and result["findings"] == original["findings"]
    assert result["acceptance_items"][1]["status"] == "failed" and interruptions == []
    assert [t["function"]["name"] for t in model.bindings[1]["tools"]] == [
        "ObservationScenarioPatch"
    ]
    assert len(model.bindings) == 2


@pytest.mark.parametrize("wrong", ["receipt", "site", "verdict"])
async def test_failed_scenario_repair_preserves_other_items_and_original_failure(wrong):
    original, criteria = observed()
    original.update(status="failed", findings=["The second saved field was lost."])
    original["acceptance_items"][1]["status"] = "failed"
    correction = {"scenarios": [story()], "bindings": [{"item_index": 0, "scenario_index": 0}]}
    if wrong == "receipt":
        correction["scenarios"][0]["assertions"] = [{"process_id": "other", "browser_step": 0}]
    elif wrong == "site":
        correction["bindings"][0]["item_index"] = 1
    else:
        correction["bindings"][0]["status"] = "passed"
    value, calls = await submit(original, criteria, correction)
    assert len(calls) == 3
    for call in calls[1:]:
        assert [tool["function"]["name"] for tool in call.tools] == ["ObservationScenarioPatch"]
    assert value["status"] == "failed" and value.get("user_answer") is None
    assert value["findings"] == original["findings"]
    a, b = value["acceptance_items"]
    assert a["status"] == "blocked" and original["acceptance_items"][0]["evidence"] in a["evidence"]
    assert a["process_ids"] == ["process-browser"] and "scenario" not in a
    assert b == original["acceptance_items"][1]


async def test_unidentifiable_hash_does_not_discard_or_promote_other_observations():
    original, criteria = observed()
    item = original["acceptance_items"][0]
    item.pop("assertions")
    item["requirement"] = "Only the first of the two fields remained."
    original.update(status="failed", findings=["The original check failed."])
    item["status"] = "failed"
    value, calls = await submit(original, criteria, {})
    assert value["status"] == "failed" and value.get("user_answer") is None
    assert value["findings"] == original["findings"] and len(calls) <= 3
    assert any(
        i["status"] == "failed" and i["evidence"].startswith(item["evidence"])
        for i in value["acceptance_items"]
    )
    assert original["acceptance_items"][1] in value["acceptance_items"]
    assert not any(
        i.get("criterion_id") == next(iter(criteria)) and i["status"] == "passed"
        for i in value["acceptance_items"]
    )


async def test_unavailable_receipt_only_blocks_affected_rows_of_a_frozen_review():
    original, criteria = observed()
    first, second = criteria
    observed_item, untouched = original["acceptance_items"]
    observed_item.pop("assertions")
    observed_item.update(criterion_id=first, requirement=criteria[first])
    original["process_ids"].append("not-in-this-run")
    observed_item["process_ids"] = [*observed_item["process_ids"], "not-in-this-run"]
    value, calls = await submit(original, criteria, {})
    assert len(calls) == 3 and value["status"] == "blocked"
    assert value.get("user_answer") is None
    assert value["acceptance_items"][1] == untouched and untouched["criterion_id"] == second
    assert value["acceptance_items"][0]["status"] == "blocked"
    assert value["acceptance_items"][0]["process_ids"] == ["process-browser"]
    assert value["acceptance_items"][0]["evidence"].startswith(observed_item["evidence"])
    assert value["process_ids"] == ["process-tests", "process-browser"]
