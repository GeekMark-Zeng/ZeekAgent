"""Report-only recovery must retain the actual execution evidence it cannot reread."""

import copy
import json

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from tests.runtime.test_assertion_citation_repair import original_report
from tests.runtime.test_report_receipt_correction import available, request
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)


async def test_format_recovery_retains_full_artifact_evidence_and_observed_visual_conclusion():
    messages = [HumanMessage(content="Keep all current acceptance requirements.")]
    evidence = []
    for index in range(12):
        text = f"BEGIN {index}\n" + "saved evidence " * 300 + f"ASSERTION {index}\n" + "end " * 300
        evidence.append(text)
        messages.extend(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": str(index),
                            "name": "read_artifact",
                            "args": {"artifact_id": f"artifact-{index}"},
                        }
                    ],
                ),
                ToolMessage(content=text, tool_call_id=str(index)),
            ]
        )
    messages.append(
        AIMessage(
            content=[
                {"type": "reasoning", "reasoning": "Private analysis must not be replayed."},
                {
                    "type": "text",
                    "text": "Observed the original mobile image: the import focus is visible.",
                },
            ]
        )
    )
    preserved = copy.deepcopy(messages)
    original = original_report()
    original["acceptance_items"][0]["scenario"]["assertions"].pop()
    original["affected_paths"] = ["../app.js"]
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = copy.deepcopy(original)
        if calls == 2:
            view = "\n".join(message.text for message in actual.messages)
            for result in evidence:
                assert result in view or json.dumps(result, ensure_ascii=False)[1:-1] in view
            assert "import focus is visible" in view
            assert "Private analysis" not in view
            assert actual.tools == []
            value["affected_paths"] = ["app.js"]
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    output = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request().override(messages=messages), handle
    )
    assert output.structured_response == {**original, "affected_paths": ["app.js"]}
    assert messages == preserved
    assert calls == 2


@pytest.mark.parametrize("status", ["passed", "failed", "blocked"])
async def test_missing_evidence_description_reuses_the_exact_original_observation(status):
    original = original_report()
    original["status"] = status
    item = original["acceptance_items"][0]
    item["status"] = status
    item["scenario"]["assertions"].pop()
    item.pop("evidence")
    if status == "failed":
        original["findings"] = ["The retained counterexample still fails."]
    preserved = copy.deepcopy(original)
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        assert calls == 1, "An existing observation needs no model regeneration."
        return ModelResponse(
            result=[AIMessage(content=json.dumps(original))], structured_response=original
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    expected = copy.deepcopy(original)
    expected["acceptance_items"][0]["evidence"] = item["scenario"]["observed"]
    assert result.structured_response == expected
    assert original == preserved
    assert calls == 1


async def test_derived_observations_stay_frozen_when_another_report_field_needs_repair():
    original = original_report()
    item = original["acceptance_items"][0]
    item["scenario"]["assertions"].pop()
    item.pop("evidence")
    original["affected_paths"] = ["../app.js"]
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        value = copy.deepcopy(original)
        if calls > 1:
            value["affected_paths"] = ["app.js"]
            value["acceptance_items"][0]["evidence"] = (
                "A rewritten observation is not authoritative."
            )
            value["acceptance_items"][0]["requirement"] = "A weaker replacement requirement."
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))], structured_response=value
        )

    result = await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(
        request(), handle
    )
    expected = copy.deepcopy(original)
    expected["affected_paths"] = ["app.js"]
    expected["acceptance_items"][0]["evidence"] = item["scenario"]["observed"]
    assert result.structured_response == expected
    assert calls == 2
