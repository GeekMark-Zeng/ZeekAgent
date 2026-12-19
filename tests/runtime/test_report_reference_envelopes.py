"""Aggregate already declared item references without another generation or execution."""

import copy
import json

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain.agents.structured_output import StructuredOutputValidationError
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage

from tests.runtime.test_verification_graph import report
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
    VerificationReportFailure,
)
from zeekagent.domain.verification import VerificationReport


@pytest.mark.parametrize("items", ["nullable_id", "empty"])
async def test_format_repair_compares_canonical_evidence_without_repeating_valid_reports(items):
    original = {
        **report(dependencies=["main.py"]),
        "acceptance_items": [
            {
                "obligation_id": None,
                "requirement": "Verify the entry point.",
                "status": "passed",
                "evidence": "The recorded assertion passed.",
                "dependency_paths": ["main.py"],
                "process_ids": [],
            }
        ]
        if items == "nullable_id"
        else [],
    }
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        assert calls <= 2, "Equivalent optional fields must not cause another format retry."
        if calls > 1:
            assert actual.tools == []
        value = (
            {**original, "acceptance_items_note": "Recorded evidence."} if calls == 1 else original
        )
        return ModelResponse(result=[AIMessage(content=json.dumps(value))])

    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Return the recorded check result.")],
    )
    response = await VerificationOutputFormat().awrap_model_call(request, handler)
    assert calls == 2
    assert response.structured_response == VerificationReport.model_validate(original).model_dump(
        mode="json"
    )


async def test_format_repair_can_conservatively_block_a_self_contradictory_pass():
    original = {
        **report(dependencies=["main.py"]),
        "acceptance_items": [
            {
                "requirement": "Verify the required rendered result.",
                "status": "blocked",
                "evidence": "The required visual observation is unavailable.",
                "dependency_paths": ["main.py"],
                "process_ids": [],
            }
        ],
    }
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        assert calls <= 2, "A contradictory pass must not create an impossible formatting loop."
        if calls == 1:
            value = {**original, "findings_placeholder": None}
        else:
            assert not actual.tools
            assert '"status":"blocked"' in actual.messages[-1].text
            value = {**original, "status": "blocked"}
        return ModelResponse(result=[AIMessage(content=json.dumps(value))])

    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Return the recorded check result.")],
    )
    response = await VerificationOutputFormat().awrap_model_call(request, handler)
    assert calls == 2
    assert response.structured_response["status"] == "blocked"
    assert response.structured_response["acceptance_items"] == original["acceptance_items"]
    assert response.structured_response["summary"] == original["summary"]


@pytest.mark.parametrize("native_rejection", [False, True])
async def test_item_references_complete_the_report_without_regenerating_facts(native_rejection):
    payload = {
        **report("blocked", dependencies=["main.py"]),
        "user_answer": "The required check remains blocked.",
        "process_ids": ["process-original"],
        "acceptance_items": [
            {
                "requirement": "Exercise the actual entry point.",
                "status": "blocked",
                "evidence": "The existing check records the unresolved environment prerequisite.",
                "dependency_paths": ["main.py", "tests/entry.py"],
                "process_ids": ["process-original", "process-entry"],
            }
        ],
    }
    payload["dependency_paths"] = ["main.py", "tests/entry.py"]
    payload["process_ids"] = ["process-original", "process-entry"]
    payload["dependency_paths"].pop()
    payload["process_ids"].pop()
    original = copy.deepcopy(payload)
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        assert calls == 1, "Already declared references must not require another model call."
        output = AIMessage(content=json.dumps(payload))
        if native_rejection:
            raise StructuredOutputValidationError(
                "VerificationReport", ValueError("Native report validation failed."), output
            )
        return ModelResponse(result=[output])

    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Return the recorded check result.")],
    )
    response = await VerificationOutputFormat().awrap_model_call(request, handler)
    expected = {
        **original,
        "dependency_paths": ["main.py", "tests/entry.py"],
        "process_ids": ["process-original", "process-entry"],
    }
    assert response.structured_response == expected
    assert payload == original
    assert calls == 1


@pytest.mark.parametrize("invalid", ["outside_path", "passing_blocked_item"])
async def test_reference_completion_preserves_invalid_or_unmet_evidence(invalid):
    payload = {
        **report("passed", dependencies=["main.py"]),
        "user_answer": "Every required check passed.",
        "acceptance_items": [
            {
                "requirement": "Required entry behavior.",
                "status": "blocked" if invalid == "passing_blocked_item" else "passed",
                "evidence": "The observed result must be preserved.",
                "dependency_paths": ["../outside.py"] if invalid == "outside_path" else ["main.py"],
                "process_ids": [],
            }
        ],
    }
    calls = 0

    async def handler(actual):
        nonlocal calls
        calls += 1
        if calls > 1:
            assert actual.tools == []
        return ModelResponse(result=[AIMessage(content=json.dumps(payload))])

    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[], profile={"tool_calling": True}),
        messages=[HumanMessage(content="Report the existing evidence.")],
    )
    if invalid == "outside_path":
        with pytest.raises(VerificationReportFailure):
            await VerificationOutputFormat().awrap_model_call(request, handler)
        assert calls == 3
    else:
        result = await VerificationOutputFormat().awrap_model_call(request, handler)
        assert calls == 2
        assert result.structured_response == {
            **{key: value for key, value in payload.items() if key != "user_answer"},
            "status": "blocked",
        }
