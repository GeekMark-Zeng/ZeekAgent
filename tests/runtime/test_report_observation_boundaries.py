"""Equivalent descriptions do not manufacture evidence or replay private payloads."""

import json

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import ValidationError

from tests.runtime.test_assertion_citation_repair import original_report
from tests.runtime.test_report_receipt_correction import available, request
from zeekagent.adapters.engines.langgraph.context.api.report_context import report_context
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
    VerificationReportFailure,
)
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.steering import TaskContractUpdate
from zeekagent.verification.report_references import (
    complete_verification_references,
)


@pytest.mark.parametrize("case", ["explicit_empty", "missing_observation", "empty_observation"])
async def test_description_completion_cannot_replace_invalid_or_missing_facts(case):
    original = original_report()
    item = original["acceptance_items"][0]
    item["scenario"]["assertions"].pop()
    if case == "explicit_empty":
        item["evidence"] = ""
    else:
        item.pop("evidence")
        if case == "missing_observation":
            item["scenario"].pop("observed")
        else:
            item["scenario"]["observed"] = ""

    async def handle(actual):
        return ModelResponse(
            result=[AIMessage(content=json.dumps(original))], structured_response=original
        )

    with pytest.raises(VerificationReportFailure):
        await VerificationOutputFormat(receipt_lookup=available).awrap_model_call(request(), handle)


def test_complete_report_evidence_does_not_replay_image_bytes_or_private_reasoning():
    messages = [
        HumanMessage(content="Verify the original image."),
        ToolMessage(
            content=[
                {"type": "text", "text": "Original image: artifact-image."},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,PRIVATE_PIXELS"}},
            ],
            tool_call_id="image",
        ),
        AIMessage(
            content=[
                {"type": "reasoning", "reasoning": "Private internal analysis."},
                {"type": "text", "text": "The original image has a visible focus ring."},
            ]
        ),
    ]
    text = "\n".join(item.text for item in report_context(messages))
    assert "artifact-image" in text
    assert "visible focus ring" in text
    assert "PRIVATE_PIXELS" not in text
    assert "Private internal analysis" not in text
    assert messages[1].content[1]["image_url"]["url"].endswith("PRIVATE_PIXELS")


@pytest.mark.parametrize("case", ["empty_item", "invalid_item", "empty_report", "invalid_report"])
def test_dependency_completion_never_overrides_explicit_or_missing_scope(case):
    original = original_report()
    item = original["acceptance_items"][0]
    if case in {"empty_item", "invalid_item"}:
        item["dependency_paths"] = [] if case == "empty_item" else None
    else:
        item.pop("dependency_paths")
        original["dependency_paths"] = [] if case == "empty_report" else [None]
    before = json.dumps(original, sort_keys=True)
    result = complete_verification_references(original)
    assert json.dumps(result, sort_keys=True) == before
    assert json.dumps(original, sort_keys=True) == before


@pytest.mark.parametrize("update", [False, True])
def test_large_artifact_contract_keeps_a_finite_resource_boundary_and_roundtrips(update):
    values = {
        "task": "Inspect the explicit immutable evidence.",
        "acceptance_criteria": ["Retain the original evidence and ownership."],
        "non_goals": [],
        "input_artifact_ids": [f"artifact-{index}" for index in range(4096)],
    }
    schema = TaskContractUpdate if update else AgentTaskContract
    if not update:
        values.update(title="Evidence", purpose="verification")
    contract = schema.model_validate(values)
    restored = schema.model_validate_json(contract.model_dump_json())
    assert restored.input_artifact_ids == values["input_artifact_ids"]
    with pytest.raises(ValidationError, match="4096"):
        schema.model_validate(
            {**values, "input_artifact_ids": [*values["input_artifact_ids"], "overflow"]}
        )
