"""Only an issued, unambiguous observation can complete the wire form of a report."""

from copy import deepcopy

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage

from tests.runtime.test_report_receipt_correction import request
from zeekagent.adapters.engines.langgraph.verification.evidence_index import EvidenceIndex
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)

PID = "process_" + "1" * 32
SNAPSHOT = "sha256:" + "2" * 64
PATH = "test_ledger.py"
NAME = "test_ledger.Persistence.test_restart"
FULL = {"process_id": PID, "test_path": PATH, "test_name": NAME}


def command(pid=PID):
    return {
        "id": pid,
        "run_id": "run-one",
        "invocation_id": "main",
        "exit_code": 0,
        "status": "exited",
        "termination_reason": "completed",
        "snapshot_digest": SNAPSHOT,
        "execution_scope": "readonly_snapshot",
        "closed_input_paths": ["ledger.py", PATH],
        "capture_config_digest": "env",
        "stderr_artifact_id": "log-1",
        "assertion_support": {
            "kind": "named_test_inputs",
            "observed_candidates": [{**FULL, "process_id": pid}],
        },
    }


def report(ref):
    return {
        "status": "passed",
        "summary": "Checked restart persistence.",
        "findings": [],
        "affected_paths": [],
        "dependency_paths": ["ledger.py", PATH],
        "acceptance_items": [
            {
                "requirement": "Persist after restart",
                "status": "passed",
                "scenario": {
                    "given": "Start with an empty store.",
                    "when": "Save A then query from a new process.",
                    "then": "The later process reads A.",
                    "observed": "The later process returned A.",
                    "oracle": "A committed entry must survive restart.",
                    "assertions": [ref],
                },
            }
        ],
    }


async def test_compact_evidence_is_resolved_before_any_format_correction():
    index = EvidenceIndex.from_receipts({PID: command()}, SNAPSHOT)
    (code,) = index.references
    original = report(code)
    calls = []

    async def handle(actual):
        calls.append(actual)
        return ModelResponse(result=[AIMessage(content="")], structured_response=deepcopy(original))

    async def receipts(ids, passing=False):
        return ids & {PID}

    result = await VerificationOutputFormat(
        receipt_lookup=receipts, evidence_index=index
    ).awrap_model_call(request(), handle)
    item = result.structured_response["acceptance_items"][0]
    assert result.structured_response["process_ids"] == [PID]
    assert item["process_ids"] == [PID]
    assert item["scenario"]["assertions"] == [{**FULL, "browser_step": None}]
    assert item["evidence"] == original["acceptance_items"][0]["scenario"]["observed"]
    assert len(calls) == 1


@pytest.mark.parametrize("issued", [True, False], ids=["current", "foreign"])
async def test_flat_short_citation_stays_bound_through_description_only_repair(issued):
    index = EvidenceIndex.from_receipts({PID: command()}, SNAPSHOT)
    (code,) = index.references
    original = report(code if issued else "E000000000000")
    original["process_ids"] = [PID]
    item = original["acceptance_items"][0]
    scenario = item.pop("scenario")
    item.update(
        process_ids=[PID],
        dependency_paths=[PATH],
        evidence=scenario.pop("observed"),
        assertions=scenario.pop("assertions"),
    )
    frozen = deepcopy(original)
    correction = {
        "scenarios": [scenario],
        "bindings": [{"item_index": 0, "scenario_index": 0}],
    }
    calls = []

    async def answer(actual):
        calls.append(actual)
        data = original if len(calls) == 1 else correction
        return ModelResponse(result=[AIMessage(content="")], structured_response=deepcopy(data))

    async def lookup(ids, passing=False):
        return ids & {PID}

    result = await VerificationOutputFormat(
        receipt_lookup=lookup, evidence_index=index
    ).awrap_model_call(request(), answer)
    restored = result.structured_response
    assert original == frozen
    assert restored["status"] == ("passed" if issued else "blocked")
    if issued:
        assert restored["acceptance_items"][0]["scenario"]["assertions"] == [
            {**FULL, "browser_step": None}
        ]
        assert len(calls) == 2
    else:
        assert not restored["acceptance_items"][0].get("scenario")


def test_only_one_matching_full_name_can_supply_the_omitted_path():
    index = EvidenceIndex.from_receipts({PID: command()}, SNAPSHOT)
    value = report({"process_id": PID, "test_name": NAME})
    result = index.bind(value)
    assert result["acceptance_items"][0]["scenario"]["assertions"] == [FULL]
    assert "test_path" not in value["acceptance_items"][0]["scenario"]["assertions"][0]


def test_short_assertions_are_wire_only_for_primary_submissions():
    from zeekagent.adapters.engines.langgraph.verification.evidence_index import allow_assertion_ids
    from zeekagent.domain.verification_routes import VerificationSubmission

    schema = VerificationSubmission.model_json_schema()
    allow_assertion_ids(schema)
    assert "process_ids" not in schema["$defs"]["VerificationReport"]["required"]
    refs = schema["$defs"]["BehaviorScenario"]["properties"]["assertions"]["items"]
    assert refs["anyOf"][1]["type"] == "string"
    original = VerificationSubmission.model_json_schema()
    assert "process_ids" in original["$defs"]["VerificationReport"]["required"]


def test_ambiguous_or_unstated_locations_are_not_fabricated():
    receipt = command()
    receipt["closed_input_paths"].append("other/" + PATH)
    receipt["assertion_support"]["observed_candidates"].append(
        {**FULL, "test_path": "other/" + PATH}
    )
    index = EvidenceIndex.from_receipts({PID: receipt}, SNAPSHOT)
    for ref in (
        {"process_id": PID, "test_name": NAME},
        {"process_id": PID},
        {"test_name": "invented"},
        {**FULL, "test_path": "wrong.py"},
        "Edeadbeef",
    ):
        assert index.bind(report(ref))["acceptance_items"][0]["scenario"]["assertions"] == [ref]


@pytest.mark.parametrize(
    "field,value",
    [
        ("exit_code", 1),
        ("status", "running"),
        ("termination_reason", "cancelled"),
        ("snapshot_digest", "stale"),
        ("closed_input_paths", ["ledger.py"]),
        ("execution_scope", "external"),
        ("assertion_support", {"kind": "receipt_only"}),
        ("id", "another-owner"),
    ],
)
def test_failed_stale_or_out_of_scope_receipts_have_no_assertion_aliases(field, value):
    assert not EvidenceIndex.from_receipts({PID: {**command(), field: value}}, SNAPSHOT).references


def test_empty_explicit_evidence_and_contradictory_verdict_are_never_overwritten():
    index = EvidenceIndex.from_receipts({PID: command()}, SNAPSHOT)
    value = report(next(iter(index.references)))
    value["acceptance_items"][0].update(status="blocked", process_ids=[], dependency_paths=[])
    result = index.bind(value)
    item = result["acceptance_items"][0]
    assert item["process_ids"] == [] and item["dependency_paths"] == []
    assert item["status"] == "blocked"
    with pytest.raises(ValueError):
        VerificationOutputFormat(evidence_index=index).validate_report(value)


def test_browser_assertions_keep_the_recorded_zero_based_step():
    observed = {
        **command(),
        "assertion_support": {},
        "assertion_references": [
            {"reference": {"process_id": PID, "browser_step": 0}, "status": "success"},
            {"reference": {"process_id": PID, "browser_step": 4}, "status": "error"},
        ],
    }
    index = EvidenceIndex.from_receipts({PID: observed}, SNAPSHOT)
    assert list(index.references.values()) == [{"process_id": PID, "browser_step": 0}]


def test_citation_codes_do_not_cross_observation_owners():
    left = EvidenceIndex.from_receipts({PID: command()}, SNAPSHOT)
    right = EvidenceIndex.from_receipts({PID: {**command(), "invocation_id": "second"}}, SNAPSHOT)
    assert left.references.keys().isdisjoint(right.references)
    assert left.references == EvidenceIndex.from_metadata(left.metadata()).references


async def test_scoped_inspection_without_any_process_does_not_require_an_empty_index_retry():
    identity = "criterion:" + "a" * 64
    original = {
        "status": "passed",
        "summary": "The two records match.",
        "findings": [],
        "affected_paths": [],
        "dependency_paths": ["source.csv"],
        "acceptance_items": [
            {
                "criterion_id": "criterion:1",
                "status": "passed",
                "evidence_kind": "inspection",
                "evidence": "The file contains two rows with amount 34.",
                "dependency_paths": ["source.csv"],
            }
        ],
    }
    calls = []

    async def answer(actual):
        calls.append(actual)
        data = original if len(calls) == 1 else {**original, "process_ids": []}
        call = {"id": f"check-{len(calls)}", "name": "VerificationReport", "args": deepcopy(data)}
        return ModelResponse(
            result=[AIMessage(content="", tool_calls=[call])], structured_response=deepcopy(data)
        )

    result = await VerificationOutputFormat(
        evidence_index=EvidenceIndex(),
        required_criteria={identity: "Compare both amounts"},
        compact_criteria=True,
        require_items=True,
    ).awrap_model_call(request(), answer)
    assert len(calls) == 1
    assert result.structured_response["process_ids"] == []
    item = result.structured_response["acceptance_items"][0]
    assert item["criterion_id"] == identity and item["requirement"] == "Compare both amounts"
    assert item["evidence_kind"] == "inspection" and "scenario" not in item
    assert item["evidence"] == original["acceptance_items"][0]["evidence"]


@pytest.mark.parametrize(
    "extra",
    [{}, {"evidence_kind": "execution"}, {"evidence_kind": "inspection", "process_ids": [PID]}],
)
def test_omitted_index_is_not_an_empty_inspection_when_execution_evidence_is_claimed(extra):
    item = {
        "status": "passed",
        "evidence": "Result",
        "requirement": "Save",
        "dependency_paths": [PATH],
    }
    data = {**report(FULL), "acceptance_items": [{**item, **extra}]}
    with pytest.raises(ValueError):
        VerificationOutputFormat(evidence_index=EvidenceIndex()).validate_report(data)
