"""Malformed assertion references must not freeze otherwise valid review facts."""

import copy
import json

import pytest
from jsonschema import Draft202012Validator
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage

from tests.runtime.test_report_receipt_correction import available, corrected_report, request
from zeekagent.adapters.engines.langgraph.verification.report_assertion_patch import (
    AssertionCitationPatch,
)
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)


def original_report(*, sole_reference=False):
    value = corrected_report()
    item = value["acceptance_items"][0]
    item["process_ids"] = ["process-browser", "process-tests"]
    item["coverage_id"] = "failure_recovery"
    item["scenario"] = {
        "given": "A committed item exists and the next storage write fails.",
        "when": "Retry a valid operation, then reload the actual page.",
        "then": "The committed state and visible state remain consistent.",
        "observed": "The prior bytes survived and the next operation retained the item.",
        "oracle": "A failed transaction cannot change the committed data.",
        "assertions": [
            *(
                []
                if sole_reference
                else [
                    {
                        "process_id": "process-browser",
                        "browser_step": 3,
                        "test_path": None,
                        "test_name": None,
                    }
                ]
            ),
            {"process_id": "process-tests", "test_name": "Inline Node storage probe"},
        ],
    }
    return value


def test_initial_and_repair_schemas_require_a_concrete_execution_reference():
    for schema in (VerificationOutputFormat().schema, AssertionCitationPatch.model_json_schema()):
        validator = Draft202012Validator(schema["$defs"]["AssertionReference"])
        receipt = {"process_id": "process-tests"}
        command = {"test_path": "test_load.py", "test_name": "test_fixed_seed"}
        assert validator.is_valid({**receipt, **command})
        assert validator.is_valid({**receipt, "browser_step": 0, "test_name": None})
        assert not validator.is_valid(receipt)
        assert not validator.is_valid({**receipt, "test_name": None, "test_path": None})
        assert not validator.is_valid({**receipt, **command, "browser_step": 0})


async def test_repeated_receipt_only_patch_preserves_a_turn_for_original_requirement_binding():
    original = original_report(sole_reference=True)
    original["process_ids"] = ["process-tests"]
    original["dependency_paths"] = ["benchmark.py"]
    item = original["acceptance_items"][0]
    item.pop("coverage_id")
    item.update(
        requirement="Measured the seeded load",
        evidence="10,000 transactions completed in the measured run.",
        process_ids=["process-tests"],
        dependency_paths=["benchmark.py"],
    )
    item["scenario"]["assertions"] = [{"process_id": "process-tests"}]
    original["acceptance_items"].append(
        {**corrected_report()["acceptance_items"][0], "process_ids": ["process-tests"]}
    )
    criterion = "criterion:" + "b" * 64
    calls = []

    async def inputs(ids):
        assert ids == {"process-tests"}
        return {"process-tests": ["benchmark.py"]}

    async def handle(actual):
        name = actual.tools[0]["function"]["name"] if calls else "VerificationReport"
        calls.append(name)
        if name == "VerificationReport":
            value = original
        elif name == "AssertionCitationPatch":
            value = {
                "replacements": [
                    {
                        "item_index": 0,
                        "assertion_index": 0,
                        "reference": {"process_id": "receipt:1"},
                    }
                ]
            }
        else:
            value = {"bindings": [{"criterion_id": "criterion:1", "item_index": None}]}
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(
        receipt_lookup=available,
        command_inputs=inputs,
        require_items=True,
        required_criteria={criterion: "Measure throughput with a fixed seed."},
    ).awrap_model_call(request(), handle)
    report = result.structured_response
    assert calls == ["VerificationReport", "AssertionCitationPatch", "GoalCriterionPatch"]
    assert report["status"] == "blocked" and not report.get("user_answer")
    retained = report["acceptance_items"][0]
    assert retained["status"] == "blocked" and "scenario" not in retained
    assert retained["process_ids"] == ["process-tests"]
    assert item["evidence"] in retained["evidence"]
    assert "named test" in retained["evidence"]
    assert report["acceptance_items"][1]["status"] == "passed"


async def test_repeated_missing_benchmark_does_not_discard_late_named_test_correction():
    original = original_report(sole_reference=True)
    item = original["acceptance_items"][0]
    item.update(process_ids=["process-browser"], dependency_paths=["test_reload.py"])
    item["scenario"]["assertions"] = [{"process_id": "process-browser"}]
    benchmark = copy.deepcopy(item)
    benchmark.update(
        process_ids=["process-tests"],
        dependency_paths=["benchmark.py"],
        requirement="Measure the workload",
        coverage_id="accepted_transition",
    )
    benchmark["scenario"]["assertions"] = [{"process_id": "process-tests"}]
    original["acceptance_items"].append(benchmark)
    calls = 0

    async def inputs(ids):
        return {"process-browser": ["test_reload.py"], "process-tests": ["benchmark.py"]}

    async def handle(actual):
        nonlocal calls
        calls += 1
        first = {"process_id": "receipt:1"}
        if calls == 3:
            first.update(test_path="test_reload.py", test_name="test_reload")
        refs = [first, {"process_id": "receipt:2"}]
        patch = {
            "replacements": [
                {"item_index": i, "assertion_index": 0, "reference": ref}
                for i, ref in enumerate(refs)
            ]
        }
        data = original if calls == 1 else patch
        return ModelResponse(result=[AIMessage(content=json.dumps(data))], structured_response=data)

    result = await VerificationOutputFormat(
        receipt_lookup=available, command_inputs=inputs
    ).awrap_model_call(request(), handle)
    supported, unsupported = result.structured_response["acceptance_items"]
    assert supported["status"] == "passed"
    assert supported["scenario"]["assertions"][0]["test_name"] == "test_reload"
    assert unsupported["status"] == "blocked" and "named test" in unsupported["evidence"]


@pytest.mark.parametrize("sole_reference", [False, True])
async def test_invalid_inline_reference_uses_a_small_patch_and_preserves_review_facts(
    sole_reference,
):
    original = original_report(sole_reference=sole_reference)
    preserved = copy.deepcopy(original)
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            value = original
        else:
            assert [tool["function"]["name"] for tool in actual.tools] == ["AssertionCitationPatch"]
            value = {
                "replacements": [
                    {
                        "item_index": 0,
                        "assertion_index": 0 if sole_reference else 1,
                        "reference": None,
                    }
                ]
            }
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    output = result.structured_response
    item = output["acceptance_items"][0]
    assert calls == 2
    assert original == preserved
    assert item["requirement"] == original["acceptance_items"][0]["requirement"]
    assert item["dependency_paths"] == ["app.js"]
    assert item["process_ids"] == ["process-browser", "process-tests"]
    if sole_reference:
        assert output["status"] == item["status"] == "blocked"
        assert "scenario" not in item
        assert "user_answer" not in output
    else:
        expected = copy.deepcopy(original)
        expected["acceptance_items"][0]["scenario"]["assertions"].pop()
        assert output == expected


@pytest.mark.parametrize("sole_reference", [False, True])
async def test_issued_coverage_text_survives_a_malformed_citation_in_main_collection(
    sole_reference,
):
    original = original_report(sole_reference=sole_reference)
    item = original["acceptance_items"][0]
    label = item.pop("requirement")
    attempts = []

    async def handle(actual):
        attempts.append(actual)
        if len(attempts) == 1:
            value = original
        else:
            assert [t["function"]["name"] for t in actual.tools] == ["AssertionCitationPatch"]
            value = {
                "replacements": [
                    {
                        "item_index": 0,
                        "assertion_index": 0 if sole_reference else 1,
                        "reference": None,
                    }
                ]
            }
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(
        receipt_lookup=available,
        require_items=True,
        report_name="PrimaryVerificationReport",
        coverage_labels={"failure_recovery": label},
    ).awrap_model_call(request(), handle)
    assert len(attempts) == 2
    (restored,) = result.structured_response["acceptance_items"]
    assert restored["requirement"] == label and "requirement" not in item
    assert restored["status"] == ("blocked" if sole_reference else "passed")
    assert restored["status"] == result.structured_response["status"]


async def test_unresolved_benchmark_citation_does_not_invalidate_repaired_sibling_evidence():
    original = original_report()
    first = original["acceptance_items"][0]
    different = copy.deepcopy(first)
    different.update(requirement="Run a fixed-seed benchmark", coverage_id="accepted_transition")
    different["scenario"]["assertions"] = [{"process_id": "process-tests"}]
    original["acceptance_items"].append(different)
    patch = {
        "replacements": [
            {"item_index": 0, "assertion_index": 1, "reference": None},
            {"item_index": 1, "assertion_index": 0, "reference": {"process_id": "process-tests"}},
        ]
    }
    attempts = iter([original, patch, {"replacements": patch["replacements"][1:]}])

    async def handle(actual):
        value = next(attempts)
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    report = result.structured_response
    supported, unresolved = report["acceptance_items"]
    assert report["status"] == "blocked" and not report.get("user_answer")
    assert unresolved["status"] == "blocked" and not unresolved.get("scenario")
    assert supported["status"] == "passed" and supported["evidence"] == first["evidence"]
    assert supported["scenario"]["assertions"] == first["scenario"]["assertions"][:1]


@pytest.mark.parametrize("defect", ["valid_site", "foreign_process", "duplicate_site"])
async def test_assertion_patch_cannot_rewrite_valid_evidence_or_borrow_receipts(defect):
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        reference = {"item_index": 0, "assertion_index": 1, "reference": None}
        if defect == "valid_site":
            reference["assertion_index"] = 0
        elif defect == "foreign_process":
            reference["reference"] = {"process_id": "foreign-process", "browser_step": 3}
        value = (
            original_report()
            if calls == 1
            else {"replacements": [reference] * (2 if defect == "duplicate_site" else 1)}
        )
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    assert calls == 3
    retained = result.structured_response
    original = original_report()
    item = retained["acceptance_items"][0]
    assert retained["status"] == item["status"] == "blocked"
    assert item["requirement"] == original["acceptance_items"][0]["requirement"]
    assert item["dependency_paths"] == original["acceptance_items"][0]["dependency_paths"]
    assert item["process_ids"] == original["acceptance_items"][0]["process_ids"]
    assert item["scenario"]["assertions"] == [
        original["acceptance_items"][0]["scenario"]["assertions"][0]
    ]
    assert retained["findings"] == original["findings"]
    assert retained.get("user_answer") is None
    assert not result.result[-1].tool_calls


@pytest.mark.parametrize("status", ["passed", "failed"])
async def test_mixed_malformed_and_unattributed_assertions_use_one_scoped_patch(status):
    original = original_report()
    original["status"] = status
    original["acceptance_items"][0]["status"] = status
    if status == "failed":
        original["findings"] = ["The storage recovery changed committed bytes."]
    second = copy.deepcopy(original["acceptance_items"][0])
    second["requirement"] = "A second retained requirement has its own declared receipts."
    second["process_ids"] = ["process-browser"]
    second["scenario"]["assertions"][1] = {"process_id": "process-tests", "browser_step": 7}
    original["acceptance_items"].append(second)
    preserved = copy.deepcopy(original)
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            value = original
        else:
            assert [tool["function"]["name"] for tool in actual.tools] == ["AssertionCitationPatch"]
            value = {
                "replacements": [
                    {"item_index": index, "assertion_index": 1, "reference": None}
                    for index in range(2)
                ]
            }
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    expected = copy.deepcopy(original)
    for item in expected["acceptance_items"]:
        item["scenario"]["assertions"].pop()
    assert result.structured_response == expected
    assert original == preserved
    assert calls == 2


async def test_missing_item_paths_do_not_spend_a_retry_before_local_reference_repair():
    original = original_report()
    item = original["acceptance_items"][0]
    item.pop("dependency_paths")
    item["scenario"]["assertions"].append({"process_id": "unavailable-probe", "browser_step": 4})
    preserved = copy.deepcopy(original)
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        if calls == 1:
            value = original
        else:
            assert [tool["function"]["name"] for tool in actual.tools] == ["AssertionCitationPatch"]
            value = {
                "replacements": [
                    {"item_index": 0, "assertion_index": index, "reference": None}
                    for index in (1, 2)
                ]
            }
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    expected = copy.deepcopy(original)
    expected["acceptance_items"][0]["dependency_paths"] = list(original["dependency_paths"])
    expected["acceptance_items"][0]["scenario"]["assertions"] = [
        expected["acceptance_items"][0]["scenario"]["assertions"][0]
    ]
    assert result.structured_response == expected
    assert calls == 2
    assert original == preserved
