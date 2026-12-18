"""Exercise actual guard order from issued test aliases through original attribution."""

import json
from copy import deepcopy

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_evidence_index import FULL, PID, SNAPSHOT, command, report
from tests.runtime.test_report_receipt_correction import request
from zeekagent.modules.agent.internal.runtime.evidence_index import EvidenceIndex
from zeekagent.modules.agent.internal.runtime.goal_progress import criterion_key
from zeekagent.modules.agent.internal.runtime.verification_output import VerificationOutputFormat


async def original_review(*, fault=None, compact=True, attribution=None):
    row = command()
    row["assertion_support"]["observed_candidates"].append(
        {**FULL, "test_name": "test_ledger.Persistence.test_cancel"}
    )
    index = EvidenceIndex.from_receipts({PID: row}, SNAPSHOT)
    a, b = index.references
    original = report(a)
    one = original["acceptance_items"][0]
    two = deepcopy(one)
    one["requirement"] = "Reopen the saved reservation."
    two["requirement"] = "Cancel the reservation."
    two["scenario"].update(
        when="Cancel the saved reservation and query the list.",
        then="The reservation is removed.",
        observed="The reservation disappeared.",
        oracle="Cancelled reservations leave the active list.",
        assertions=[b],
    )
    original["acceptance_items"].append(two)
    if fault == "duplicate":
        original["acceptance_items"].append(deepcopy(two))
    source = one["requirement"] + " " + two["requirement"]
    if fault == "gap":
        source = source.replace(" Cancel", " Keep the audit trail. Cancel")
    if fault == "quoted":
        source = one["requirement"] + "\n> Keep the reference example.\n" + two["requirement"]
    if attribution is not None:
        source = "Open my booking.\nCancel it. Confirm both operations."
    if fault == "similar":
        source = source.replace("saved", "second saved")
    if fault == "split":
        one["requirement"] = one["requirement"].removesuffix(".")
        source = one["requirement"] + two["requirement"]
    if fault == "recount":
        two["scenario"]["assertions"] = [a]
    if fault == "receipt":
        two["scenario"]["assertions"] = [{**FULL, "test_name": "test_not_offered"}]
        two["process_ids"] = [PID]
    if fault == "only-inspection":
        two.pop("scenario")
        two.update(evidence_kind="inspection", evidence="A cancellation function exists.")
    required = {
        criterion_key("acceptance", text): text
        for text in (one["requirement"], two["requirement"], source)
    }
    assignment = list(required)[-1]
    minimums = {key: 1 for key in required if key != assignment}
    calls = []

    async def handle(actual):
        calls.append(actual)
        if len(calls) == 1:
            value = original
        elif actual.tools[0]["function"]["name"] == "AssignedSourcePatch":
            value = {"source_bindings": attribution or [[], []]}
        else:
            value = {"bindings": [{"criterion_id": assignment, "item_index": None}]}
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    async def known(ids, passing=False):
        return ids & {PID}

    fmt = VerificationOutputFormat(
        receipt_lookup=known,
        evidence_index=index,
        require_items=True,
        compact_criteria=True,
        required_criteria=required,
        assigned_criteria=frozenset({assignment}),
        execution_minimums=minimums,
        compact_sim=compact,
    )
    prompt = request()
    prompt.messages.append(
        ToolMessage(content="irrelevant raw log " * 800, name="run_validation", tool_call_id="one")
    )
    result = await fmt.awrap_model_call(prompt, handle)
    return result.structured_response, calls, assignment, source


async def test_sim_binds_fully_quoted_issued_execution_results_without_an_extra_call():
    value, calls, assignment, source = await original_review()
    assert len(calls) == 1 and value["status"] == "passed"
    first, second, original = value["acceptance_items"]
    assert original["criterion_id"] == assignment and original["requirement"] == source
    assert first["evidence"] in original["evidence"] and second["evidence"] in original["evidence"]
    assert original["process_ids"] == [PID] and "scenario" not in original


@pytest.mark.parametrize(
    "indices",
    [
        [[0], [1], [0, 1]],
        [[0], [1]],
        [[0], [], [0, 1]],
        [[0], [1], [0, 2]],
        [[0], [1], [1, 1]],
        [[0], [0], [0]],
        [[0], [1], [0, 1], [1]],
    ],
)
async def test_assigned_passages_require_an_explicit_scoped_map_over_all_frozen_text(indices):
    response, calls, key, source = await original_review(attribution=indices)
    correction = calls[1]
    expected = "passed" if indices == [[0], [1], [0, 1]] else "blocked"
    assert response["status"] == expected
    assert [t["function"]["name"] for t in correction.tools] == ["AssignedSourcePatch"]
    prompt = "\n".join(m.text for m in correction.messages)
    assert "source_passages" in prompt and "irrelevant raw log" not in prompt
    assert "item_index" in prompt and "observation_ref" not in prompt
    if indices == [[0], [1], [0, 1]]:
        assert len(calls) == 2 and response["status"] == "passed"
        a, b, result = response["acceptance_items"]
        assert result["criterion_id"] == key and result["requirement"] == source
        assert result["process_ids"] == [PID] and "scenario" not in result
        assert all(result["evidence"].count(x["evidence"]) == 1 for x in [a, b])
    else:
        assert response["status"] == "blocked"
        assert not any(
            item.get("criterion_id") == key and item["status"] == "passed"
            for item in response["acceptance_items"]
        )
        assert len(calls) <= 3


@pytest.mark.parametrize(
    "fault",
    ["gap", "similar", "duplicate", "receipt", "only-inspection", "recount", "split", "quoted"],
)
async def test_uncertain_coverage_requires_an_explicit_binding_and_keeps_the_gap(fault):
    value, calls, _, _ = await original_review(fault=fault)
    assert len(calls) == 2 and value["status"] == "blocked"
    correction = "GoalCriterionPatch" if fault in {"split", "quoted"} else "AssignedSourcePatch"
    assert [t["function"]["name"] for t in calls[1].tools] == [correction]


async def test_citation_only_correction_retains_exact_observations_without_resending_raw_logs():
    _, calls, _, source = await original_review(fault="gap")
    text = "\n".join(m.text for m in calls[1].messages)
    assert source in text and "The reservation disappeared." in text
    assert "irrelevant raw log" not in text


async def test_standard_retains_its_original_explicit_patch_path():
    value, calls, _, _ = await original_review(compact=False)
    assert len(calls) == 2 and value["status"] == "blocked"
    assert any("irrelevant raw log" in m.text for m in calls[1].messages)


def test_sim_shortens_report_help_without_changing_schema_constraints():
    def schema(compact):
        return VerificationOutputFormat(
            compact_sim=compact,
            require_items=True,
            compact_criteria=True,
            required_criteria={criterion_key("acceptance", "Persist."): "Persist."},
            evidence_index=EvidenceIndex(),
        ).schema

    def constraints(value):
        if isinstance(value, list):
            return [constraints(item) for item in value]
        if isinstance(value, dict):
            return {
                k: constraints(v) for k, v in value.items() if k not in {"title", "description"}
            }
        return value

    before, after = schema(False), schema(True)
    assert constraints(before) == constraints(after)
    assert "Persist." in after["description"]
    assert len(json.dumps(after)) < len(json.dumps(before)) * 0.85


@pytest.mark.parametrize(
    "case",
    [
        "supported",
        "missing-clause",
        "wrong-assertion",
        "declined",
        "mapped",
        "unmapped",
        "wrong-index",
        "missing-map",
        "malformed-map",
    ],
)
async def test_one_scoped_patch_can_attribute_repaired_scenarios_without_changing_observations(
    case,
):
    index = EvidenceIndex.from_receipts({PID: command()}, SNAPSHOT)
    (code,) = index.references
    value = report(code)
    row = value["acceptance_items"][0]
    scenario = row.pop("scenario")
    value["process_ids"] = [PID]
    row.update(evidence=scenario.pop("observed"), process_ids=[PID])
    scenario.pop("assertions")
    value["acceptance_items"].append(
        {
            "status": "passed",
            "requirement": "Document the interface.",
            "evidence_kind": "inspection",
            "dependency_paths": ["README.md"],
            "evidence": "The guide describes the restart command.",
        }
    )
    value["dependency_paths"].append("README.md")
    repair_map = case in {"missing-map", "malformed-map"}
    mapped = repair_map or case in {"mapped", "unmapped", "wrong-index"}
    source = (
        "Reopen my saved entry. Explain how to restart."
        if mapped
        else "Reopen my saved entry and explain how to restart."
    )
    first, second, assignment = keys = [
        criterion_key("acceptance", text)
        for text in [row["requirement"], "Document the interface.", source]
    ]
    original = deepcopy(value)
    calls = []

    async def known(ids, passing=False):
        return ids & {PID}

    async def handle(actual):
        calls.append(actual)
        if len(calls) == 1:
            reply = value
        elif actual.tools[0]["function"]["name"] in {
            "AssignedScenarioPatch",
            "MappedScenarioPatch",
        }:
            parts = [
                {"source_quote": "Reopen my saved entry", "evidence_ref": "observation:1"},
                {"source_quote": "and explain how to restart.", "evidence_ref": "observation:2"},
            ]
            reply = {
                "scenarios": [scenario],
                "bindings": [
                    {
                        "item_index": 0,
                        "scenario_index": 0,
                        "assertion_ids": ["E0123456789ab" if case == "wrong-assertion" else code],
                    }
                ],
                "original_parts": parts[:1] if case == "missing-clause" else parts,
            }
            if mapped:
                reply.pop("original_parts")
                reply["source_bindings"] = [
                    [0],
                    [1] if case == "mapped" else [] if case == "unmapped" else [7],
                ]
                if case == "missing-map":
                    reply.pop("source_bindings")
                if case == "malformed-map":
                    reply["source_bindings"] = [[0], ["1"]]
            elif case == "declined":
                reply.pop("original_parts")
        elif actual.tools[0]["function"]["name"] == "AssignedSourcePatch":
            reply = {"source_bindings": [[0], [1] if repair_map else []]}
        else:
            reply = {"bindings": [{"criterion_id": assignment, "item_index": None}]}
        return ModelResponse(
            result=[AIMessage(content=json.dumps(reply))], structured_response=reply
        )

    fmt = VerificationOutputFormat(
        receipt_lookup=known,
        evidence_index=index,
        require_items=True,
        compact_criteria=True,
        required_criteria=dict(
            zip(keys, (row["requirement"], "Document the interface.", source), strict=True)
        ),
        assigned_criteria=frozenset({assignment}),
        execution_minimums={first: 1},
        compact_sim=True,
    )
    result = (await fmt.awrap_model_call(request(), handle)).structured_response
    assert value == original
    assert [t["function"]["name"] for t in calls[1].tools] == [
        "MappedScenarioPatch" if mapped else "AssignedScenarioPatch"
    ]
    prompt = "\n".join(m.text for m in calls[1].messages)
    assert source in prompt and "item_index" in prompt
    assert ("observation_ref" in prompt) == (not mapped)
    if repair_map:
        assert [t["function"]["name"] for t in calls[2].tools] == ["AssignedSourcePatch"]
        retry = "\n".join(m.text for m in calls[2].messages)
        assert row["evidence"] in retry and "available_assertions" not in retry
        assert calls[0].messages[0].text not in retry
    if repair_map or case in {"supported", "mapped"}:
        assert len(calls) == (3 if repair_map else 2) and result["status"] == "passed"
        a, b, combined = result["acceptance_items"]
        assert combined["criterion_id"] == assignment and combined["requirement"] == source
        assert a["evidence"] in combined["evidence"] and b["evidence"] in combined["evidence"]
        assert b["criterion_id"] == second
        assert a["scenario"]["assertions"] == [{**FULL, "browser_step": None}]
    else:
        assert len(calls) == (2 if case == "unmapped" else 3) and result["status"] == "blocked"
        if case != "wrong-assertion":
            assert result["acceptance_items"][0]["scenario"]["observed"] == row["evidence"]
