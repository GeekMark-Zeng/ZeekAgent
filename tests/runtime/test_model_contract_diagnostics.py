"""Observed structured-output contracts remain diagnosable without recording private metadata."""

import json
from uuid import uuid4

import httpx2
import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.structured_output import AutoStrategy, StructuredOutputError
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from tests.integration.test_models import STREAMS, binding
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_graph_stream import app as app
from tests.runtime.test_graph_stream import observed as observed
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_graph import report
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.structured_output import (
    StructuredOutputFormat,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.domain.verification import VerificationReport


@pytest.mark.parametrize("protocol", ["openai_chat", "openai_responses"])
async def test_rejected_native_output_preserves_observed_contract_and_completion(
    app, observed, protocol
):
    run, observer, _ = observed

    async def authorize(selected):
        pass

    factory = ModelFactory(
        app.state.credentials,
        authorize,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text=STREAMS[protocol]().replace("Hello", "## Private report"),
            )
        ),
    )
    async with factory.open(binding(protocol), callbacks=[observer]) as model:
        graph = create_agent(
            model,
            response_format=AutoStrategy(VerificationReport.model_json_schema()),
            middleware=[StructuredOutputFormat(VerificationReport)],
        )
        with pytest.raises(StructuredOutputError):
            await graph.ainvoke({"messages": [HumanMessage(content="Private assignment")]})

    context = await observer.contexts.get(session_id=run.session_id)
    diagnostics = {item.code: item.details for item in context.diagnostics}
    assert diagnostics["model_output_contract"] == {
        "strategy": "provider",
        "format": "json_schema",
        "schema_name": "VerificationReport",
        "strict": True,
        "tools_count": 0,
        "observation_scope": "bound_model_parameters",
    }
    completion = diagnostics["model_output_completion"]
    assert completion["text_characters"] == len("## Private report")
    assert completion["tool_call_count"] == 0
    if protocol == "openai_chat":
        assert completion["finish_reason"] == "stop"
    else:
        assert completion["status"] == "completed"
    assert "Private" not in json.dumps(diagnostics)


@pytest.mark.parametrize("automatic", [False, True])
async def test_tool_output_contract_records_actual_strategy(app, observed, automatic):
    run, observer, _ = observed

    async def authorize(selected):
        pass

    selected = binding("openai_chat")
    selected.provider.integration_id = "chatopenai"
    selected.profile.structured_output = False
    factory = ModelFactory(
        app.state.credentials,
        authorize,
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text=tool_stream(
                    [
                        (
                            "VerificationReport",
                            {**report(), "user_answer": "The source check passed."},
                        )
                    ]
                ),
            )
        ),
    )
    async with factory.open(selected, callbacks=[observer]) as model:
        if automatic:
            model.metadata = {
                **(model.metadata or {}),
                "zeek_capabilities": {"native_schema": False, "forced_tools": False},
            }
        result = await create_agent(
            model,
            response_format=AutoStrategy(VerificationReport.model_json_schema()),
            middleware=[
                StructuredOutputFormat(
                    VerificationReport, prefer_tool=True, repair_locally=not automatic
                )
            ],
        ).ainvoke({"messages": [HumanMessage(content="Verify the change.")]})
    assert result["structured_response"]["status"] == "passed"
    context = await observer.contexts.get(session_id=run.session_id)
    diagnostics = {item.code: item.details for item in context.diagnostics}
    assert diagnostics["model_output_contract"] == {
        "strategy": "tool",
        "format": "tool_call",
        "schema_name": "VerificationReport",
        "strict": None,
        "tools_count": 1,
        "tool_choice": "auto" if automatic else "required",
        "observation_scope": "bound_model_parameters",
    }
    assert diagnostics["model_output_completion"]["tool_call_count"] == 1


@pytest.mark.parametrize("structured", [False, True])
async def test_completion_metadata_allowlist_excludes_secrets_and_free_form_reasons(
    app, observed, structured
):
    run, observer, _ = observed
    identifier = uuid4()
    await observer.on_chat_model_start(
        {},
        [[HumanMessage(content="Private assignment")]],
        run_id=identifier,
        invocation_params={
            **(
                {
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {
                            "name": "VerificationReport",
                            "strict": True,
                            "schema": {"description": "Private schema text", "type": "object"},
                        },
                    }
                }
                if structured
                else {}
            ),
            "api_key": "Private request secret",
        },
    )
    await observer.on_llm_end(
        LLMResult(
            generations=[
                [
                    ChatGeneration(
                        message=AIMessage(
                            content="Private output",
                            response_metadata={
                                "finish_reason": "Private secret in finish reason",
                                "stop_reason": "max_tokens",
                                "status": "incomplete",
                                "incomplete_details": {
                                    "reason": "max_output_tokens",
                                    "secret": "Private nested secret",
                                },
                                "headers": {"Authorization": "Private bearer secret"},
                                "request_id": "Private identifier",
                                "zeek_provider_transport": {
                                    "request_max_output_tokens": 128000,
                                    "response_max_output_tokens": 128000,
                                    "reported_output_tokens": 4018,
                                    "request_id": "req_diagnostic",
                                    "response_status": "incomplete",
                                    "headers": {"authorization": "Private secret"},
                                },
                            },
                        )
                    )
                ]
            ]
        ),
        run_id=identifier,
    )
    context = await observer.contexts.get(session_id=run.session_id)
    diagnostics = {item.code: item.details for item in context.diagnostics}
    assert diagnostics["model_output_completion"] == {
        "text_characters": len("Private output"),
        "tool_call_count": 0,
        "invalid_tool_call_count": 0,
        "finish_reason": "other",
        "stop_reason": "max_tokens",
        "status": "incomplete",
        "incomplete_reason": "max_output_tokens",
    }
    assert "Private" not in json.dumps(diagnostics)
    assert "req_diagnostic" not in json.dumps(diagnostics)


@pytest.mark.parametrize("native", [True, False])
async def test_nested_plain_summary_does_not_inherit_outer_report_contract(app, observed, native):
    run, observer, _ = observed
    plain = FakeMessagesListChatModel(
        responses=[AIMessage(content="Plain summary")], callbacks=[observer]
    )
    nested_contexts = []

    class NestedSummary(AgentMiddleware):
        async def awrap_model_call(self, request, handler):
            await plain.ainvoke([HumanMessage(content="Summarize the context.")])
            nested_contexts.append(await observer.contexts.get(session_id=run.session_id))
            return await handler(request)

    async def authorize(selected):
        pass

    selected = binding("openai_chat")
    selected.profile.structured_output = native
    completion = {**report(), "user_answer": "The assigned check passed."}

    def respond(request):
        parameters = json.loads(request.content)
        assert not parameters.get("tools")
        mode = parameters.get("response_format", {}).get("type")
        if native:
            assert mode == "json_schema"
        else:
            assert mode in (None, "json_object")
            assert "VerificationReport" in parameters["messages"][-1]["content"]
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, text=json_stream(completion)
        )

    factory = ModelFactory(
        app.state.credentials, authorize, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected, callbacks=[observer]) as model:
        result = await create_agent(
            model,
            response_format=AutoStrategy(VerificationReport.model_json_schema()),
            middleware=[StructuredOutputFormat(VerificationReport), NestedSummary()],
        ).ainvoke({"messages": [HumanMessage(content="Verify the change.")]})
    assert result["structured_response"]["status"] == "passed"
    assert len(nested_contexts) == 1
    assert not any(item.code == "model_output_contract" for item in nested_contexts[0].diagnostics)
    completion = next(
        item.details
        for item in nested_contexts[0].diagnostics
        if item.code == "model_output_completion"
    )
    assert completion["text_characters"] == len("Plain summary")
    outer = await observer.contexts.get(session_id=run.session_id)
    assert any(item.code == "model_output_contract" for item in outer.diagnostics)
    if not native:
        contract = next(
            item.details for item in outer.diagnostics if item.code == "model_output_contract"
        )
        assert contract["tools_count"] == 0
        assert contract["strategy"] == "local"
        assert contract["schema_validation"] == "local"
        assert contract["schema_name"] == "VerificationReport"
