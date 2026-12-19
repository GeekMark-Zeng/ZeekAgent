"""Use eligible receipts in the main collector and never ask to fabricate an assignment."""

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


async def run_with_bad_cell(*, status="passed", eligible=False, compact=True, mixed=False):
    index = EvidenceIndex.from_receipts({PID: command()}, SNAPSHOT)
    (code,) = index.references
    value = report(code)
    value["status"] = status
    value["summary"] = "Persisted records. A separate limit applies."
    value["findings"] = ["Retain the existing limit."]
    bad = deepcopy(value["acceptance_items"][0])
    bad["requirement"] = "Recover the journal"
    bad["scenario"]["assertions"] = ["E000000000000"]
    if eligible:
        bad["process_ids"] = [PID]
    if status == "failed":
        bad["status"] = "failed"
    value["acceptance_items"].append(bad)
    if mixed:
        sibling = deepcopy(bad)
        sibling["requirement"] = "Verify the earlier test still exercises restart"
        sibling["scenario"]["assertions"].append(code)
        value["acceptance_items"].append(sibling)
    calls = []

    async def known(ids, passing=False):
        return ids & {PID}

    async def respond(actual):
        calls.append(actual)
        reply = (
            deepcopy(value)
            if len(calls) == 1
            else {"replacements": [{"item_index": 1, "assertion_index": 0, "reference": None}]}
        )
        return ModelResponse(result=[AIMessage(content="")], structured_response=reply)

    fmt = VerificationOutputFormat(
        receipt_lookup=known,
        require_items=True,
        report_name="PrimaryVerificationReport",
        compact_sim=compact,
        evidence_index=index,
    )
    result = await fmt.awrap_model_call(request(), respond)
    return calls, result.structured_response


@pytest.mark.parametrize("status", ["passed", "failed", "blocked"])
async def test_definitely_unavailable_sim_citations_block_locally_without_another_request(status):
    calls, report = await run_with_bad_cell(status=status)
    assert len(calls) == 1
    assert report["status"] == ("failed" if status == "failed" else "blocked")
    assert report["findings"] == ["Retain the existing limit."]
    good, bad = report["acceptance_items"]
    assert good["status"] == "passed" and good["process_ids"] == [PID]
    assert bad["status"] != "passed" and "scenario" not in bad and not bad.get("process_ids")
    assert "E000000000000" not in str(report)


async def test_an_unavailable_extra_citation_does_not_erase_an_independent_current_assertion():
    calls, result = await run_with_bad_cell(status="blocked", mixed=True)
    assert len(calls) == 1
    assert result["status"] == "blocked"
    _, bad, sibling = result["acceptance_items"]
    assert bad["status"] == "blocked"
    assert sibling["status"] == "passed" and sibling["process_ids"] == [PID]
    assert len(sibling["scenario"]["assertions"]) == 1


def test_read_only_sim_report_offers_only_the_current_short_citations():
    index = EvidenceIndex.from_receipts({PID: command()}, SNAPSHOT)
    fmt = VerificationOutputFormat(
        evidence_index=index, compact_sim=True, report_name="PrimaryVerificationReport"
    )
    definition = fmt.schema["$defs"]["BehaviorScenario"]["properties"]["assertions"]["items"]
    offered = next(item for item in definition["anyOf"] if item.get("type") == "string")
    assert offered.get("enum") == sorted(index.references)


@pytest.mark.parametrize("alternative", ["eligible", "standard"])
async def test_an_allowed_receipt_or_standard_policy_keeps_the_correction_step(alternative):
    calls, report = await run_with_bad_cell(
        eligible=alternative == "eligible", compact=alternative != "standard"
    )
    assert len(calls) == 2
    assert calls[1].tools[0]["function"]["name"] == "AssertionCitationPatch"
    assert report["status"] == "blocked"
