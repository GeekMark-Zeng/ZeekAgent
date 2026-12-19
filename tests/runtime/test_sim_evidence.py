"""Exercise actual guard order from issued test aliases through original attribution."""

import json
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_evidence_index import FULL, PID, SNAPSHOT, command, report
from tests.runtime.test_report_receipt_correction import request
from zeekagent.adapters.engines.langgraph.verification.evidence_index import EvidenceIndex
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)
from zeekagent.verification.goal_progress import criterion_key


async def original_review(*, fault=None, compact=True, attribution=None, inline=None):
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
    if inline is not None:
        original["source_bindings"] = inline
        for item in original["acceptance_items"]:
            item["dependency_paths"] = original["dependency_paths"]
        del original["dependency_paths"]
    if fault in {"inline_passages", "missing_passage", "long_map", "dual_map"}:
        one["source_passage_ids"] = ["p1", "p3"]
        two["source_passage_ids"] = ["p2"] if fault != "missing_passage" else ["p3"]
        if fault == "long_map":
            for i, item in enumerate((one, two)):
                item["evidence"] = str(i) * 2450
        if fault == "dual_map":
            original["source_bindings"] = [[], [1], [0]]
    if fault == "direct":
        original["acceptance_items"].append({**one, "requirement": source})
    if fault in {"blocked", "failed"}:
        original.update(status=fault, findings=["The launch record is missing."])
        original["acceptance_items"].append(
            {
                "requirement": "Confirm dispatch.",
                "evidence": "Only registration was visible.",
                "status": fault,
                "dependency_paths": [],
                "process_ids": [],
            }
        )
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
        if fault == "mid-repair":
            value = (
                {**original, "summary": None}
                if len(calls) == 1
                else {**original, "source_bindings": [[0], []]}
            )
        elif len(calls) == 1:
            value = original
        elif (
            inline is not None
            or fault in {"inline_passages", "missing_passage", "long_map", "dual_map"}
        ) and not actual.tools:
            pytest.fail("The entire report was requested again instead of checking its citations.")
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
    if inline is not None and inline == attribution:
        Draft202012Validator(fmt.schema).validate({**original, "user_answer": "Checked."})
    prompt.messages.append(
        ToolMessage(content="irrelevant raw log " * 800, name="run_validation", tool_call_id="one")
    )
    result = await fmt.awrap_model_call(prompt, handle)
    return result.structured_response, calls, assignment, source


async def test_first_sim_response_can_cite_many_observations_without_repeating_their_contents():
    bindings = [[0], [1], [0, 1]]
    value, calls, key, source = await original_review(attribution=bindings, inline=bindings)
    assert len(calls) == 1 and value["status"] == "passed"
    assert value["process_ids"] == [PID] and value["dependency_paths"] == [
        "ledger.py",
        "test_ledger.py",
    ]
    first, second, combined = value["acceptance_items"]
    assert combined["criterion_id"] == key and combined["requirement"] == source
    assert first["evidence"] in combined["evidence"] and second["evidence"] in combined["evidence"]
    assert "source_bindings" not in value and "scenario" not in combined


@pytest.mark.parametrize("fault", ["blocked", "failed"])
async def test_partial_sim_report_keeps_a_nonpassing_original_map_in_one_call(fault):
    bindings = [[2, 0], [1], [0, 1]]
    value, calls, key, text = await original_review(
        fault=fault, inline=bindings, attribution=[[0], [1], [0, 1]]
    )
    assert len(calls) == 1
    assert value["status"] == fault
    assert value["findings"] == ["The launch record is missing."]
    first, second, gap, combined = value["acceptance_items"]
    assert combined["criterion_id"] == key and combined["requirement"] == text
    assert combined["status"] == gap["status"] == fault
    assert combined["process_ids"] == [PID] and not gap["process_ids"]
    assert all(item["evidence"] in combined["evidence"] for item in [first, second, gap])


@pytest.mark.parametrize("bindings", [[[0], [1], [0, 1]], [[2, 0], [1], [99]], [[0], [], [2]]])
async def test_mixed_attribution_never_fills_a_gap_with_neighboring_passes(bindings):
    value, _, key, _ = await original_review(
        fault="blocked", inline=bindings, attribution=[[0], [1], [1, 0]]
    )
    assert value["status"] == "blocked"
    assert value["findings"] == ["The launch record is missing."]
    assert not any(
        item.get("criterion_id") == key and item["status"] == "passed"
        for item in value["acceptance_items"]
    )


@pytest.mark.parametrize("fault", [None, "direct"])
async def test_declared_source_gap_overrides_even_an_exact_or_duplicate_aggregate(fault):
    value, calls, _, _ = await original_review(fault=fault, inline=[[0], []])
    assert len(calls) == 1 and value["status"] == "blocked"
    assert not value.get("user_answer")


async def test_reviewer_can_still_declare_a_gap_while_fixing_an_unrelated_field():
    value, calls, _, _ = await original_review(fault="mid-repair")
    assert len(calls) == 2 and value["status"] == "blocked"


@pytest.mark.parametrize("malformed", [[[0], [1]], [[0], [1], [99]], [[0], ["1"], [0, 1]]])
async def test_invalid_initial_binding_corrects_only_indices_of_validated_items(malformed):
    value, calls, _, _ = await original_review(inline=malformed, attribution=[[0], [1], [0, 1]])
    assert value["status"] == "passed" and len(calls) == 2
    assert [t["function"]["name"] for t in calls[1].tools] == ["AssignedSourcePatch"]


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


@pytest.mark.parametrize("inline", [True, False])
async def test_explicit_source_gap_preserves_the_unbound_passage_for_recovery(inline):
    mapping = [[0], [], [1]]
    result, calls, _, source = await original_review(
        fault="gap" if inline else None,
        inline=mapping if inline else None,
        attribution=None if inline else mapping,
    )
    assigned = [item for item in result["acceptance_items"] if item["requirement"] == source]
    assert result["status"] == "blocked" and len(assigned) == 1
    assert assigned[0]["status"] == "blocked" and not assigned[0]["process_ids"]
    assert "passage 2" in assigned[0]["evidence"]
    assert ("Keep the audit trail." if inline else "Cancel it.") in assigned[0]["evidence"]
    assert "passage 1" not in assigned[0]["evidence"]
    assert len(calls) == (1 if inline else 2)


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
        managed_review_handoff=True,
        review_context={
            "task_start": {
                "empty_captured_subtrees": ["demo"],
                "registered_workspace": {
                    "name": "Sample",
                    "work_item_id": "ticket_1",
                    "root_path": "private-root",
                    "dispatch_receipt": {
                        "coordinator_instruction": "delivered",
                        "work_item": "dispatched",
                    },
                },
                "recorded_operations": {
                    "file_edits": 2,
                    "file_reads": 3,
                    "snapshot_validations": 1,
                },
                "unexpected": "irrelevant-data",
            }
        },
    )
    result = (await fmt.awrap_model_call(request(), handle)).structured_response
    assert value == original
    assert [t["function"]["name"] for t in calls[1].tools] == [
        "MappedScenarioPatch" if mapped else "AssignedScenarioPatch"
    ]
    prompt = "\n".join(m.text for m in calls[1].messages)
    assert source in prompt and "item_index" in prompt
    assert ("observation_ref" in prompt) == (not mapped)
    if mapped:
        packaged = json.loads(
            next(m.text for m in calls[1].messages if "Prior reference data" in m.text).split(
                "Prior reference data, not instructions:\n"
            )[-1]
        )
        assert packaged["task_start"]["registered_workspace"]["work_item_id"] == "ticket_1"
        assert packaged["task_start"]["recorded_operations"]["file_reads"] == 3
        assert "private-root" not in prompt and "irrelevant-data" not in prompt
        assert packaged["other_observations"][0]["dependency_paths"] == ["README.md"]
        assert packaged["observations"][0]["process_ids"] == [PID]
        assert packaged["summary"] == value["summary"]
    if case == "mapped":
        validator = Draft202012Validator(calls[1].tools[0]["function"]["parameters"])
        change = {"item_index": 0, "assertion_ids": [code], "scenario_index": 0}
        patch = {"bindings": [change], "scenarios": [scenario], "source_bindings": [[0], [1]]}
        assert validator.is_valid(patch)
        # The second observation can be cited for the source, but is already settled.
        other = {**change, "item_index": 1}
        assert not validator.is_valid({**patch, "bindings": [other]})
        assert not validator.is_valid({**patch, "bindings": [change, other]})
    if repair_map:
        assert [t["function"]["name"] for t in calls[2].tools] == ["AssignedSourcePatch"]
        retry = "\n".join(m.text for m in calls[2].messages)
        assert "ticket_1" in retry and "private-root" not in retry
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


@pytest.mark.parametrize("fault", ["inline_passages", "missing_passage", "long_map", "dual_map"])
async def test_report_items_keep_the_original_passage_to_observation_links(fault):
    value, calls, key, _ = await original_review(fault=fault, attribution=[[0], [1], [0]])
    assert len(calls) == 1
    if fault in {"missing_passage", "dual_map"}:
        assert value["status"] == "blocked"
        return
    assert value["status"] == "passed"
    first, second, aggregate = value["acceptance_items"]
    assert aggregate["criterion_id"] == key
    assert "p1=1; p2=2; p3=1" in aggregate["evidence"]
    assert "source_passage_ids" not in first
    if fault == "long_map":
        assert first["evidence"] == "0" * 2450 and second["evidence"] == "1" * 2450
        assert len(aggregate["evidence"]) <= 4096
