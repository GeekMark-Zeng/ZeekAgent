"""Observe which guidance reaches the actual model without changing verification routing."""

import json

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.verification import VerificationCheck
from zeekagent.modules.agent.internal.harnesses.prompt_composer import outcome_prompt
from zeekagent.modules.agent.internal.verification.verification_delta import evidence_instructions


async def review_requests(execution, tmp_path, path, requirement, **fields):
    session = await configure(execution, tmp_path, checks=[], max_repairs=0)
    document = json.loads(execution[4].read_text())
    document["settings"]["pipeline"]["intent"] = "always"
    execution[4].write_text(json.dumps(document))
    draft = decision()
    draft["independent_verification"] = True
    draft["acceptance_outcomes"][0].update(requirement=requirement, **fields)
    reviews = []
    implementations = []

    async def respond(payload):
        name = schema_name(payload)
        if name == "IntentDecision":
            return json_stream(draft)
        if name == "VerificationReport":
            reviews.append(str(payload["messages"]))
            return json_stream(report("blocked", [path]))
        implementations.append(str(payload["messages"]))
        if len(implementations) == 1:
            return tool_stream([("write_file", {"path": path, "content": "/* fixture */"})])
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert any(p.phase == "verify" and p.status == "failed" for p in run.phases), run.reason
    assert reviews and implementations
    assert requirement in reviews[0] and requirement in implementations[0]
    return implementations[0], reviews[0]


async def test_a_command_only_review_does_not_demand_browser_navigation(execution, tmp_path):
    _, review = await review_requests(
        execution, tmp_path, "query.mjs", "Read JSON on stdin and return the total for each group."
    )
    assert "test_name" in review
    assert "browser_begin_form_edit" not in review
    assert "Data semantics need separate assertions" not in review


def test_sim_shortens_only_the_explanation_above_the_identical_cli_obligations():
    from zeekagent.modules.agent.internal.verification.behavior_coverage import (
        implementation_contract,
    )

    intent = decision()
    intent["acceptance_outcomes"][0].update(
        requirement="Save the invoice through the CLI.", kind="transaction", persistent=True
    )
    contract = implementation_contract(intent)
    texts = {}
    for mode in ["sim", "standard"]:
        config = RunConfiguration.model_construct(
            harness=HarnessPolicy(mode=mode, source="draft", version=2)
        )
        texts[mode] = outcome_prompt(config, contract)
        assert json.loads(texts[mode].split("\n")[-1]) == contract
        assert "minimum_launches_in_same_test" in texts[mode]
    assert len(texts["sim"]) < len(texts["standard"])


def test_sim_command_review_keeps_exact_authorized_ids_and_the_missing_evidence_rule():
    check = VerificationCheck(
        name="acceptance", stage="review", requires_process=True, instructions="Check the CLI."
    )
    ids = ["first", "second"]
    text = evidence_instructions(check, ids, command_only=True)
    assert len(text) < len(evidence_instructions(check, ids))
    assert json.loads(text.split("Offered IDs: ")[-1]) == ids
    assert "actual entry point" in text and "blocked" in text
    check.requires_process = False
    assert evidence_instructions(check, ids, command_only=True) == evidence_instructions(check, ids)


async def test_a_cli_transaction_does_not_instruct_the_implementer_to_edit_browser_forms(
    execution, tmp_path
):
    implementation, _ = await review_requests(
        execution,
        tmp_path,
        "order.py",
        "Persist an order through the Python CLI.",
        kind="transaction",
        persistent=True,
    )
    assert "minimum_launches_in_same_test" in implementation
    assert "browser_begin_form_edit" not in implementation


@pytest.mark.parametrize("viewport", ["narrow", "desktop"])
async def test_persistent_edits_keep_native_browser_checks_for_both_roles(
    execution, tmp_path, viewport
):
    requests = await review_requests(
        execution,
        tmp_path,
        "index.html",
        "Edit a saved order.",
        kind="editing",
        viewports=[viewport],
        persistent=True,
    )
    for text in requests:
        assert "browser_begin_form_edit" in text and "browser_verify_form_values" in text
        assert viewport in text
