"""Confirm an already-issued assertion when only the item's parallel index is corrupt."""

from copy import deepcopy

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage

from tests.runtime.test_evidence_index import PID, SNAPSHOT, command, report
from tests.runtime.test_report_receipt_correction import request
from zeekagent.adapters.engines.langgraph.verification.evidence_index import EvidenceIndex
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)

INDEX = "process_" + "1" * 8 + "2" * 24
OTHER = "process_" + "2" * 32
STEP = {"process_id": PID, "browser_step": 7}


async def collect(
    *, existing=False, different=False, unissued=False, declared=True, ambiguous=False
):
    receipt = command()
    receipt.pop("assertion_support")
    receipt["assertion_references"] = [{"status": "success", "reference": STEP}]
    index = EvidenceIndex.from_receipts({} if unissued else {PID: receipt}, SNAPSHOT)
    original = report(STEP)
    original["process_ids"] = [OTHER, PID] if declared else [OTHER]
    item = original["acceptance_items"][0]
    item["process_ids"] = [INDEX]
    if ambiguous:
        item["scenario"]["assertions"].append({"process_id": OTHER, "browser_step": 2})
    sibling = deepcopy(item)
    sibling["requirement"] = "Check a different property"
    sibling["process_ids"] = [PID]
    sibling["scenario"]["assertions"] = [STEP]
    original["acceptance_items"].append(sibling)
    captured = deepcopy(original)
    calls = []

    async def handle(actual):
        calls.append(actual)
        if len(calls) == 1:
            data = original
        else:
            sites = [
                {
                    "item_index": 0,
                    "assertion_index": 0,
                    "reference": {"process_id": "receipt:1", "browser_step": 6 if different else 7},
                }
            ]
            if ambiguous:
                sites.append({"item_index": 0, "assertion_index": 1, "reference": None})
            data = {"replacements": sites}
        return ModelResponse(result=[AIMessage(content="")], structured_response=deepcopy(data))

    async def lookup(ids, passing=False):
        return frozenset(ids & ({PID, OTHER, INDEX} if existing and not passing else {PID, OTHER}))

    result = await VerificationOutputFormat(
        receipt_lookup=lookup, evidence_index=index
    ).awrap_model_call(request(), handle)
    assert original == captured
    return result.structured_response, calls


async def test_confirmation_of_the_original_issued_assertion_repairs_only_the_unavailable_index():
    output, calls = await collect()
    assert len(calls) == 2
    assert '"confirm_assertion_index"' in str(calls[1].messages)
    repaired, unaffected = output["acceptance_items"]
    assert output["status"] == repaired["status"] == "passed"
    assert repaired["process_ids"] == [PID]
    assert repaired["scenario"]["assertions"] == [{**STEP, "test_name": None, "test_path": None}]
    assert unaffected["scenario"] == repaired["scenario"]
    assert output["process_ids"] == [OTHER, PID]


@pytest.mark.parametrize(
    "variant",
    [
        {"existing": True},
        {"different": True},
        {"unissued": True},
        {"declared": False},
        {"ambiguous": True},
    ],
)
async def test_index_repair_cannot_replace_real_receipts_or_introduce_a_new_observation(variant):
    output, _ = await collect(**variant)
    assert output["status"] != "passed"
    assert output["acceptance_items"][0]["status"] != "passed"
