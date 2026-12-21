"""Exercise the installed Anthropic adapter on the actual intent and verification contracts."""

import json
from copy import deepcopy

import httpx2
import pytest
from anthropic import transform_schema
from jsonschema import Draft202012Validator
from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain.agents.structured_output import AutoStrategy
from langchain_core.messages import AIMessage, HumanMessage

from tests.integration.test_models import anthropic_stream, binding
from tests.integration.test_models import credentials as credentials
from tests.runtime.test_intent_pipeline import decision
from tests.runtime.test_provider_capability_combinations import LocalModel
from zeekagent.adapters.engines.langgraph.agent.internal.planning.intent import IntentFormat
from zeekagent.adapters.engines.langgraph.execution.api.structured_output import (
    StructuredOutputFormat,
)
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)
from zeekagent.adapters.models.api.models import ModelFactory
from zeekagent.adapters.models.internal.integrations.model_capabilities import provider_capabilities


async def classify(credentials, answers, *, native=True):
    chosen = binding("anthropic_messages")
    chosen.profile.structured_output = native
    sent = []

    async def authorize(model):
        assert model.model_ref == chosen.model_ref

    def respond(request):
        sent.append(json.loads(request.content))
        answer = answers[len(sent) - 1]
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=anthropic_stream().replace('"Hello"', json.dumps(json.dumps(answer))),
        )

    factory = ModelFactory(credentials, authorize, transport=httpx2.MockTransport(respond))
    middleware = IntentFormat(pending_inputs=["Check the project."])
    frozen = deepcopy(middleware.schema)
    async with factory.open(chosen) as model:
        graph = create_agent(
            model,
            tools=[],
            response_format=AutoStrategy(middleware.schema),
            middleware=[middleware],
        )
        result = await graph.ainvoke(
            {"messages": [HumanMessage(content="Check the project.")]},
            config={"recursion_limit": 4},
        )
    assert middleware.schema == frozen
    return result["structured_response"], sent


async def test_native_intent_reaches_anthropic_with_equivalent_conditional_outcomes(credentials):
    response, sent = await classify(credentials, [decision("question")])
    assert response["intent"] == "question"
    (request,) = sent
    assert request["max_tokens"] == 128
    assert not request.get("tools")
    schema = request["output_config"]["format"]["schema"]
    Draft202012Validator.check_schema(schema)
    projected = Draft202012Validator(schema)
    for intent in ["question", "research", "code_change", "debug"]:
        for verify in [True, False]:
            value = {**decision(), "intent": intent, "needs_verification": verify}
            assert projected.is_valid(value)
            required = verify and intent in {"code_change", "debug"}
            assert projected.is_valid({**value, "acceptance_outcomes": []}) != required
            value.pop("acceptance_outcomes")
            assert projected.is_valid(value) != required


@pytest.mark.parametrize("native", [True, False], ids=["structured", "text"])
async def test_local_outcome_validation_rejects_an_incomplete_implementation(credentials, native):
    invalid = {**decision(), "acceptance_outcomes": []}
    result, sent = await classify(credentials, [invalid, decision()], native=native)
    assert len(sent) == 2
    assert bool(sent[0].get("output_config", {}).get("format")) == native
    assert not sent[1].get("tools")
    assert (
        result["acceptance_outcomes"][0]["requirement"] == "Deliver the requested workspace change."
    )


def selected(protocol):
    profile = {"tool_calling": True, "structured_output": True}
    return LocalModel(
        responses=[],
        profile=profile,
        metadata=provider_capabilities(None, protocol).model_metadata(profile),
    )


async def test_schema_selection_follows_each_fallback_binding():
    middleware = IntentFormat(pending_inputs=["Check the project."])
    schemas = []

    async def handle(request):
        schemas.append(
            request.response_format.to_model_kwargs()["response_format"]["json_schema"]["schema"]
        )
        return ModelResponse(result=[AIMessage(content="ok")], structured_response=decision())

    for protocol in ("openai_chat", "anthropic_messages", "openai_responses"):
        request = ModelRequest(model=selected(protocol), messages=[HumanMessage(content="Check.")])
        await middleware.awrap_model_call(request, handle)
    assert schemas[0] == schemas[2] == middleware.schema
    assert "anyOf" in schemas[1] and "allOf" not in schemas[1]


async def test_unrepresentable_nested_alternatives_use_the_original_local_validator():
    # A required-only branch inside an observable check cannot be erased from the schema.
    schema = {
        "type": "object",
        "title": "Observations",
        "properties": {"result": {"type": "string"}},
        "allOf": [{"anyOf": [{"required": ["result"]}]}],
    }
    responses = iter(["{}", '{"result":"observed"}'])

    async def handle(request):
        assert request.response_format is None
        return ModelResponse(result=[AIMessage(content=next(responses))])

    request = ModelRequest(
        model=selected("anthropic_messages"), messages=[HumanMessage(content="Check.")]
    )
    outcome = await StructuredOutputFormat(schema).awrap_model_call(request, handle)
    assert outcome.structured_response == {"result": "observed"}


async def test_a_scenario_field_named_then_is_not_a_schema_condition():
    schema = VerificationOutputFormat(require_items=True).schema
    actual = []

    async def handle(request):
        assert request.response_format is not None
        wire = request.response_format.to_model_kwargs()["response_format"]["json_schema"]
        actual.append(transform_schema(wire["schema"]))
        return ModelResponse(result=[AIMessage(content="candidate")])

    request = ModelRequest(
        model=selected("anthropic_messages"), messages=[HumanMessage(content="Review.")]
    )
    await StructuredOutputFormat(schema).awrap_model_call(request, handle)
    (projected,) = actual
    assert "then" in projected["$defs"]["BehaviorScenario"]["properties"]
    report = {
        "user_answer": "Review complete.",
        "summary": "Summary.",
        "findings": [],
        "affected_paths": [],
        "dependency_paths": [],
        "process_ids": [],
    }
    validator = Draft202012Validator(projected)
    assert validator.is_valid({**report, "status": "blocked"})
    for status in ["passed", "failed"]:
        assert not validator.is_valid({**report, "status": status, "acceptance_items": []})


async def test_command_and_browser_assertions_stay_mutually_exclusive_in_the_native_schema():
    schema = VerificationOutputFormat().schema
    actual = []

    async def handle(request):
        wire = request.response_format.to_model_kwargs()["response_format"]["json_schema"]
        actual.append(transform_schema(wire["schema"]))
        return ModelResponse(result=[AIMessage(content="candidate")])

    request = ModelRequest(
        model=selected("anthropic_messages"), messages=[HumanMessage(content="Review.")]
    )
    await StructuredOutputFormat(schema).awrap_model_call(request, handle)
    (projected,) = actual
    allowed = Draft202012Validator(projected["$defs"]["AssertionReference"])
    process = {"process_id": "proc"}
    command = {**process, "test_path": "test.py", "test_name": "test_feature"}
    assert allowed.is_valid(command)
    assert allowed.is_valid({**process, "browser_step": 0})
    assert not allowed.is_valid(process)
    assert not allowed.is_valid({"browser_step": 0})
    assert not allowed.is_valid({**command, "browser_step": 0})
