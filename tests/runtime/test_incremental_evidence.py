"""An independent Sim review can renew an execution claim without transcribing a scenario."""

import json
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage

from tests.runtime.test_evidence_index import FULL, PATH, PID, SNAPSHOT, command, report
from tests.runtime.test_report_receipt_correction import request
from zeekagent.adapters.engines.langgraph.verification.evidence_index import (
    EvidenceIndex,
    offer_evidence,
)
from zeekagent.adapters.engines.langgraph.verification.goal_criterion_references import (
    presented_review_context,
)
from zeekagent.adapters.engines.langgraph.verification.incremental_evidence import (
    ReviewObservations,
)
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)
from zeekagent.domain.verification import VerificationReport
from zeekagent.verification.goal_progress import criterion_key


def follow_up():
    prior = report(FULL)
    row = prior["acceptance_items"][0]
    prior["process_ids"] = [PID]
    row.update(
        criterion_id=criterion_key("acceptance", row["requirement"]),
        evidence="Persisted by the first check.",
        dependency_paths=["ledger.py", PATH],
        process_ids=[PID],
    )
    return {
        "review_mode": "follow_up",
        "same_capture_policy": True,
        "same_requirements": True,
        "after": {"digest": SNAPSHOT, "snapshot_id": "two"},
        "unchanged_acceptance_items": VerificationReport.model_validate(prior).model_dump(
            mode="json"
        )["acceptance_items"],
    }


def offer(scope, incremental=True):
    return offer_evidence(json.dumps(scope), {PID: command()}, SNAPSHOT, incremental=incremental)


async def test_reviewer_explicitly_confirms_a_frozen_scenario_with_a_new_current_judgment():
    scope = follow_up()
    (prior,) = scope["unchanged_acceptance_items"]
    contract = offer(scope)
    view = json.loads(presented_review_context(contract, formal=True))
    key = view["unchanged_acceptance_items"][0]["review_ref"]
    comment = "The new help text does not affect the persistence result."
    value = {
        "status": "passed",
        "summary": "Checked the update.",
        "findings": [],
        "affected_paths": [],
        "user_answer": "Persistence confirmed.",
        "acceptance_items": [
            {"confirmed_observation": key, "status": "passed", "evidence": comment}
        ],
    }
    consulted = []

    async def receipts(ids, passing=False):
        consulted.extend(ids)
        return ids & {PID}

    fmt = VerificationOutputFormat(
        evidence_index=EvidenceIndex.from_metadata(view["issued_evidence"]),
        receipt_lookup=receipts,
        compact_sim=True,
        managed_review_handoff=True,
        review_context=json.loads(contract),
        require_items=True,
        required_criteria={prior["criterion_id"]: prior["requirement"]},
        execution_minimums={prior["criterion_id"]: 1},
        compact_criteria=True,
    )
    Draft202012Validator(fmt.schema).validate(value)
    calls = []

    async def respond(actual):
        calls.append(actual)
        return ModelResponse(result=[AIMessage(content="")], structured_response=deepcopy(value))

    actual = (await fmt.awrap_model_call(request(), respond)).structured_response
    assert len(calls) == 1 and PID in consulted
    assert actual["acceptance_items"] == [{**prior, "evidence": comment}]
    assert actual["process_ids"] == [PID]
    assert actual["dependency_paths"] == ["ledger.py", PATH]


@pytest.mark.parametrize(
    "reason",
    [
        "off",
        "fresh",
        "scope",
        "environment",
        "snapshot",
        "unscoped",
        "stale",
        "failed",
        "inspection",
        "extra",
        "duplicate",
        "regression",
    ],
)
def test_the_service_never_offers_ineligible_execution_observations(reason):
    scope = follow_up()
    (row,) = scope["unchanged_acceptance_items"]
    if reason == "fresh":
        scope["review_mode"] = "initial"
    if reason == "scope":
        scope["same_requirements"] = False
    if reason == "environment":
        scope["same_capture_policy"] = False
    if reason == "snapshot":
        scope["after"]["digest"] = "other"
    if reason == "unscoped":
        row["dependency_paths"] = []
    if reason == "stale":
        row["scenario"]["assertions"][0]["test_name"] = "different_test"
    if reason == "failed":
        row["status"] = "failed"
    if reason == "inspection":
        row["evidence_kind"] = "inspection"
    if reason == "extra":
        row["process_ids"].append("process_extra")
    if reason == "duplicate":
        scope["unchanged_acceptance_items"].append(row)
    if reason == "regression":
        row["obligation_id"] = "test-change:" + "a" * 64
    assert "review_refs" not in json.loads(offer(scope, reason != "off"))


@pytest.mark.parametrize("bad", ["missing", "other", "mixed", "duplicated", "verdict", "empty"])
def test_unrecognized_or_edited_shortcuts_cannot_change_the_original_facts(bad):
    scope = json.loads(offer(follow_up()))
    (key,) = scope["review_refs"]
    row = {"confirmed_observation": key, "status": "passed", "evidence": "Rechecked."}
    value = {"acceptance_items": [row]}
    if bad == "other":
        scope["after"]["snapshot_id"] = "other"
    if bad == "mixed":
        row["process_ids"] = ["foreign"]
    if bad == "duplicated":
        value["acceptance_items"].append(row)
    if bad == "verdict":
        row["status"] = "failed"
    if bad == "empty":
        row["evidence"] = " "
    if bad == "missing":
        scope["issued_evidence"] = {}
    issued = EvidenceIndex.from_metadata(scope["issued_evidence"])
    assert ReviewObservations.from_scope(scope, issued).expand(value) == value
