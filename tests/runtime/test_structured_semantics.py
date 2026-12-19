"""Structured replies must pass domain validators before being admitted."""

import json

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from tests.runtime.test_intent_pipeline import decision
from tests.runtime.test_provider_capability_combinations import LocalModel, selected_model
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_constraint_intent import (
    ScopedIntentDecision,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.structured_output import (
    StructuredOutputFormat,
)
from zeekagent.adapters.models.internal.integrations.model_capabilities import (
    provider_capabilities,
)
from zeekagent.domain.errors import ServiceError


def invalid_scope():
    value = decision()
    value["task_constraint"].update(
        action="restrict",
        evidence="Only the workspace may change.",
        write_scope={
            "allow": [{"kind": "subtree", "path": ".", "operations": ["write"]}],
            "deny": [],
        },
    )
    return value


@pytest.mark.parametrize("native", [False, True])
async def test_domain_invalid_scope_uses_bounded_format_repair_without_replaying_tools(native):
    model = selected_model()
    if native:
        profile = {"tool_calling": True, "structured_output": True}
        model = LocalModel(
            responses=[AIMessage(content="")],
            profile=profile,
            metadata=provider_capabilities("chatanthropic", "anthropic_messages").model_metadata(
                profile
            ),
        )
    saved = ToolMessage(content="Original write already committed.", tool_call_id="original-write")
    calls = []

    async def handle(request):
        calls.append(request)
        value = invalid_scope() if len(calls) == 1 else decision()
        assert saved in request.messages
        if len(calls) > 1:
            assert request.tools == [] and request.tool_choice is None
            assert "task_constraint.write_scope.allow.0.path" in request.messages[-1].text
        return ModelResponse(
            result=[AIMessage(content=json.dumps(value))],
            structured_response=value if native and len(calls) == 1 else None,
        )

    result = await StructuredOutputFormat(ScopedIntentDecision).awrap_model_call(
        ModelRequest(model=model, messages=[saved, HumanMessage(content="Continue safely.")]),
        handle,
    )
    assert result.structured_response == decision()
    assert len(calls) == 2


async def test_repeated_domain_invalid_scope_never_becomes_an_authorization():
    calls = []

    async def handle(request):
        calls.append(request)
        return ModelResponse(result=[AIMessage(content=json.dumps(invalid_scope()))])

    with pytest.raises(ServiceError) as failure:
        await StructuredOutputFormat(ScopedIntentDecision).awrap_model_call(
            ModelRequest(model=selected_model(), messages=[HumanMessage(content="Inspect only.")]),
            handle,
        )
    assert failure.value.details["reason"] == "structured_validation_failed"
    assert len(calls) == 3


async def test_native_result_tool_repair_keeps_exactly_one_acknowledgement():
    profile = {"tool_calling": True, "structured_output": True}
    model = LocalModel(
        responses=[AIMessage(content="")],
        profile=profile,
        metadata=provider_capabilities("chatopenai", "openai_chat").model_metadata(profile),
    )
    call = {
        "id": "returned",
        "name": ScopedIntentDecision.model_json_schema()["title"],
        "args": invalid_scope(),
    }
    receipt = ToolMessage(content="Returned result", tool_call_id="returned")
    attempts = []

    async def handle(request):
        attempts.append(request)
        if len(attempts) == 1:
            return ModelResponse(
                result=[AIMessage(content="", tool_calls=[call]), receipt],
                structured_response=invalid_scope(),
            )
        assert [item for item in request.messages if isinstance(item, ToolMessage)] == [receipt]
        assert request.tools == [] and request.tool_choice is None
        return ModelResponse(result=[AIMessage(content=json.dumps(decision()))])

    result = await StructuredOutputFormat(ScopedIntentDecision, prefer_tool=True).awrap_model_call(
        ModelRequest(model=model, messages=[HumanMessage(content="Review only.")]), handle
    )
    assert result.structured_response == decision()
    assert len(attempts) == 2
